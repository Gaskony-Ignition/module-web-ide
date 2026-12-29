def doGet(request, session):
	"""Test probe: reads the gateway directly, never through AlarmDemo.* scripts.

	    ?cmd=tags&paths=[AlarmDemo]a/b,...   value and quality of each tag
	    ?cmd=tagtree&provider=AlarmDemo      count of tags, alarm definitions, folders; persistence of named tags
	    ?cmd=alarms[&open=1]                 every alarm in the live status table (open: not Cleared, Acknowledged)
	    ?cmd=write&paths=..&values=[..]      test set-up: write tags
	    ?cmd=ackall                          test set-up: acknowledge everything
	    ?cmd=userschedule&names=a,b          the schedule each demo user is on
	    ?cmd=setschedule&name=&schedule=     test set-up: move a demo user behind the page's back
	    ?cmd=delroster&name=                 test set-up: delete a demo roster
	    ?cmd=makedb&name=Test...             test set-up: make a second SQLite connection
	    ?cmd=settingsfile                    the demo's alarm-demo-settings.json
	    ?cmd=projects                        project names on the gateway
	    ?cmd=shelved                         shelved alarm paths
	    ?cmd=unshelveall                     test set-up: unshelve the demo's alarms
	    ?cmd=scan                            project scan: pick up files changed on disk
	    ?cmd=eventrows&areas=A,B&hours=N     rows in alarm_events for those areas over the window
	    ?cmd=journalacts[&hours=8&provider=&journal=]  distinct alarms that went active, and how many were acknowledged
	    ?cmd=journalcount[&hours=8]          events the journal profile returns for the window
	    ?cmd=activations&areas=A,B&hours=N   activation rows per priority for those areas
	    ?cmd=rosterset&name=&users=a,b       test set-up: replace a roster's members
	    ?cmd=dropdb&name=Test...             remove a connection a test made
	    ?cmd=sql&q=<name>[&since=<ms>][&until=<ms>]a fixed set of read-only journal queries (see QUERIES)
	    ?cmd=resource&type=<t>&name=<n>      one gateway config resource (exists, config)
	    ?cmd=resources&type=<t>              names of a config resource type
	    ?cmd=people                          users of the default source, schedule names
	    ?cmd=wipe&confirm=wipe-the-demo      delete everything Setup creates, back to a blank gateway (refused on a shared one)

	Docstring inside the def on purpose: see the demo's own endpoint.
	"""
	import traceback
	from java.io import File

	params = request['params']
	cmd = params.get('cmd', '')

	# TEST-ONLY PROJECT. It can write tags and delete what Setup makes. The WebDev resource requires a logged-in user
	# with the Administrator role (HTTP Basic, the gateway's own admin login), so nobody else can reach it, and it does
	# not exist on a gateway until tests/lib/load.sh puts it there; tests/lib/unload.sh removes it.
	# Never load it on a real or shared gateway.

	def resource(typeId, name):
		from java.lang import Throwable as JThrowable
		try:
			return system.config.getResource(moduleId='ignition', typeId=typeId, name=name)
		except (JThrowable, Exception):
			return None

	def plain(x):
		return system.util.jsonDecode(system.util.jsonEncode(x))

	def shelvedPaths():
		# getShelvedPaths returns shelve records that print as "{<alarm path>, usr:..., expiration: ...}"
		import re
		return [re.match(r'\{(.*?), usr:', unicode(x)).group(1) for x in system.alarm.getShelvedPaths()]

	QUERIES = {
		'tables': "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name",
		'count': "SELECT COUNT(*) FROM alarm_events WHERE source LIKE 'prov:AlarmDemo:%'",
		'countsince': "SELECT COUNT(*) FROM alarm_events WHERE source LIKE 'prov:AlarmDemo:%' AND CAST(eventtime AS INTEGER) >= ?",
		'countbetween': "SELECT COUNT(*) FROM alarm_events WHERE source LIKE 'prov:AlarmDemo:%' AND CAST(eventtime AS INTEGER) >= ? AND CAST(eventtime AS INTEGER) < ?",
		'bytype': "SELECT eventtype, COUNT(*) FROM alarm_events WHERE source LIKE 'prov:AlarmDemo:%' AND CAST(eventtime AS INTEGER) >= ? GROUP BY eventtype ORDER BY eventtype",
		'acks': "SELECT source, eventtype FROM alarm_events WHERE source LIKE 'prov:AlarmDemo:%' AND eventtype = 2 AND CAST(eventtime AS INTEGER) >= ? ORDER BY CAST(eventtime AS INTEGER)",
		'events': "SELECT source, eventtype, CAST(eventtime AS INTEGER) FROM alarm_events WHERE source LIKE 'prov:AlarmDemo:%' AND CAST(eventtime AS INTEGER) >= ? ORDER BY CAST(eventtime AS INTEGER)",
		'days': "SELECT COUNT(DISTINCT strftime('%Y-%m-%d', CAST(eventtime AS INTEGER)/1000, 'unixepoch')) FROM alarm_events WHERE source LIKE 'prov:AlarmDemo:%'",
		'span': "SELECT MIN(CAST(eventtime AS INTEGER)), MAX(CAST(eventtime AS INTEGER)) FROM alarm_events WHERE source LIKE 'prov:AlarmDemo:%'",
		'dbfile': "PRAGMA database_list",
	}

	try:
		if cmd == 'tags':
			paths = [p for p in params.get('paths', '').split(',') if p]
			qvs = system.tag.readBlocking(paths)
			return {'json': {'ok': True, 'tags': dict(
				[(p, {'value': (None if q.value is None else (q.value if isinstance(q.value, (int, long, float, bool)) else unicode(q.value))),
				      'good': bool(q.quality.isGood()), 'quality': unicode(q.quality)})
				 for p, q in zip(paths, qvs)])}}

		if cmd == 'tagtree':
			provider = params.get('provider', 'AlarmDemo')
			root = system.tag.getConfiguration('[%s]' % provider, True)[0]
			counts = {'folders': 0, 'tags': 0, 'alarms': 0}
			byType = {}
			areas = []
			perArea = {}
			def walk(node, top, area):
				for t in node.get('tags', None) or []:
					tt = unicode(t.get('tagType'))
					# _types_ is the provider's own folder of UDT definitions, not the demo's
					if top and unicode(t.get('name')) == '_types_':
						continue
					if top:
						area = unicode(t.get('name'))
					if tt == 'Folder':
						counts['folders'] += 1
						if top:
							areas.append(area)
						walk(t, False, area)
					else:
						perArea[area] = perArea.get(area, 0) + 1
						counts['tags'] += 1
						byType[tt] = byType.get(tt, 0) + 1
						counts['alarms'] += len(t.get('alarms', None) or [])
			walk(root, True, '')
			persistence = {}
			for p in [x for x in params.get('paths', '').split(',') if x]:
				cfg = system.tag.getConfiguration('[%s]%s' % (provider, p), False)[0]
				persistence[p] = unicode(cfg['valuePersistence']) if 'valuePersistence' in cfg.keys() else u'<unset>'
			return {'json': {'ok': True, 'counts': counts, 'areas': sorted(areas), 'perArea': perArea, 'persistence': persistence}}

		if cmd == 'alarms':
			rows = []
			for e in system.alarm.queryStatus(provider=[params.get('provider', 'AlarmDemo')]):
				state = unicode(e.getState())
				if params.get('open', '') and state == u'Cleared, Acknowledged':
					continue
				rows.append({'source': unicode(e.getSource()), 'state': state, 'priority': unicode(e.getPriority())})
			return {'json': {'ok': True, 'alarms': rows}}

		if cmd == 'write':
			# test set-up only: put the plant in a known state without using the demo's own Reset
			paths = [p for p in params.get('paths', '').split(',') if p]
			if [p for p in paths if not (p.startswith('[AlarmDemo]') or p.startswith('[edge]'))]:
				return {'json': {'ok': False, 'error': 'write is limited to the demo providers, [AlarmDemo] and [edge]'}}
			values = system.util.jsonDecode(params.get('values', '[]'))
			res = system.tag.writeBlocking(paths, values)
			return {'json': {'ok': all([r.isGood() for r in res]), 'quality': [unicode(r) for r in res]}}

		if cmd == 'ackall':
			# test set-up only: clear the board without using the demo's own Acknowledge all
			ids = [unicode(e.getId()) for e in system.alarm.queryStatus(
				state=['ActiveUnacked', 'ClearUnacked'], provider=[params.get('provider', 'AlarmDemo')])]
			if ids:
				system.alarm.acknowledge(ids, 'probe set-up', 'probe')
			return {'json': {'ok': True, 'acknowledged': len(ids)}}

		if cmd == 'userschedule':
			names = [u for u in params.get('names', '').split(',') if u]
			out = {}
			for n in names:
				u = system.user.getUser('default', n)
				out[n] = unicode(u.get('schedule')) if u is not None else None
			return {'json': {'ok': True, 'schedules': out}}

		if cmd == 'setschedule':
			# test set-up: put a demo user on a schedule behind the page's back
			name = params.get('name', '')
			if name not in ('jsmith', 'achen', 'rpatel', 'dwilson', 'moconnor', 'shaddad', 'tnguyen'):
				return {'json': {'ok': False, 'error': 'only the demo users'}}
			u = system.user.getUser('default', name)
			u.set('schedule', params.get('schedule', 'Always'))
			system.user.editUser('default', u)
			return {'json': {'ok': True}}

		if cmd == 'delroster':
			name = params.get('name', '')
			if name not in ('Operations', 'Maintenance', 'Management'):
				return {'json': {'ok': False, 'error': 'only the demo rosters'}}
			res = resource('roster-config', name)
			if res is not None:
				system.config.delete(moduleId='ignition', typeId='roster-config', name=name, signature=res.getSignature(), actor='probe')
			return {'json': {'ok': True}}

		if cmd == 'makedb':
			name = params.get('name', '')
			if not name.startswith('Test'):
				return {'json': {'ok': False, 'error': 'only Test* connections'}}
			cfg = {'connectURL': 'jdbc:sqlite:${data}/' + name + '.db', 'driver': 'SQLite', 'translator': 'SQLITE', 'username': '', 'password': None,
			       'connectionProps': '', 'connectionResetParams': '', 'defaultTransactionLevel': 'DEFAULT', 'evictionRate': -1, 'evictionTests': 3,
			       'evictionTime': 1800000, 'failoverMode': 'STANDARD', 'failoverProfile': '', 'includeSchemaInTableName': False, 'poolInitSize': 0,
			       'poolMaxActive': 4, 'poolMaxIdle': 8, 'poolMaxWait': 5000, 'poolMinIdle': 0, 'slowQueryLogThreshold': 60000, 'testOnBorrow': True,
			       'testOnReturn': False, 'testWhileIdle': False, 'validationQuery': 'SELECT 1', 'validationSleepTime': 10000}
			system.config.create(moduleId='ignition', typeId='database-connection', name=name, config=cfg, description='test', actor='probe')
			return {'json': {'ok': True}}

		if cmd == 'settingsfile':
			f = File('data/alarm-demo-settings.json')
			text = unicode(open(f.getAbsolutePath()).read()) if f.exists() else None
			return {'json': {'ok': True, 'exists': f.exists(), 'config': system.util.jsonDecode(text) if text else None}}

		if cmd == 'projects':
			return {'json': {'ok': True, 'projects': sorted([unicode(x) for x in system.project.getProjectNames()])}}

		if cmd == 'shelved':
			return {'json': {'ok': True, 'paths': sorted(shelvedPaths())}}

		if cmd == 'unshelveall':
			paths = [x for x in shelvedPaths() if x.startswith('prov:%s:' % params.get('provider', 'AlarmDemo'))]
			if paths:
				system.alarm.unshelve(paths)
			return {'json': {'ok': True, 'unshelved': len(paths)}}

		if cmd == 'scan':
			# pick up project files changed on disk (tests/lib/break.sh edits the gateway's copy)
			system.project.requestScan()
			return {'json': {'ok': True}}

		if cmd == 'journalcount':
			from java.util import Date
			end = Date()
			start = Date(end.getTime() - int(params.get('hours', '8')) * 3600000)
			evts = list(system.alarm.queryJournal(journalName=params.get('journal', 'AlarmDemo'), startDate=start, endDate=end))
			areas = [a for a in params.get('areas', '').split(',') if a]
			prov = params.get('provider', 'AlarmDemo')
			if areas:
				evts = [e for e in evts if [a for a in areas if unicode(e.getSource()).startswith('prov:%s:/tag:%s/' % (prov, a))]]
			return {'json': {'ok': True, 'count': len(evts)}}

		if cmd == 'eventrows':
			# rows of alarm_events (one per transition) for the given areas over the last N hours, without Diagnostic priority:
			# the Journal table's default filters list Low to Critical only
			areas = [a for a in params.get('areas', '').split(',') if a]
			since = system.date.toMillis(system.date.addHours(system.date.now(), -int(params.get('hours', '24'))))
			where = ' OR '.join(["source LIKE ?"] * len(areas))
			ds = system.db.runPrepQuery("SELECT COUNT(*) FROM alarm_events WHERE priority > 0 AND CAST(eventtime AS INTEGER) >= ? AND (" + where + ")",
				[long(since)] + ['prov:AlarmDemo:/tag:%s/%%' % a for a in areas], 'AlarmDemoDB')
			return {'json': {'ok': True, 'rows': int(ds.getValueAt(0, 0))}}

		if cmd == 'journalacts':
			# distinct alarms that went active in the window, counted from the journal's own events (works on Edge)
			from java.util import Date
			end = Date()
			start = Date(end.getTime() - int(params.get('hours', '8')) * 3600000)
			prov = params.get('provider', 'AlarmDemo')
			ids = set()
			acked = set()
			areas = [a for a in params.get('areas', '').split(',') if a]
			for e in system.alarm.queryJournal(journalName=params.get('journal', 'AlarmDemo'), source=['prov:%s:*' % prov], startDate=start, endDate=end):
				if areas and not [a for a in areas if unicode(e.getSource()).startswith('prov:%s:/tag:%s/' % (prov, a))]:
					continue
				if e.getActiveData() is not None:
					ids.add(unicode(e.getId()))
				if e.getAckData() is not None:
					acked.add(unicode(e.getId()))
			return {'json': {'ok': True, 'activations': len(ids), 'acknowledged': len(ids & acked)}}

		if cmd == 'activations':
			# activation rows (eventtype 0) per priority for the given areas, over the last N hours
			areas = [a for a in params.get('areas', '').split(',') if a]
			since = system.date.toMillis(system.date.addHours(system.date.now(), -int(params.get('hours', '24'))))
			where = ' OR '.join(["source LIKE ?"] * len(areas))
			ds = system.db.runPrepQuery(
				"SELECT priority, COUNT(*) FROM alarm_events WHERE eventtype = 0 AND CAST(eventtime AS INTEGER) >= ? AND (" + where + ") GROUP BY priority",
				[long(since)] + ['prov:AlarmDemo:/tag:%s/%%' % a for a in areas], 'AlarmDemoDB')
			names = ['Diagnostic', 'Low', 'Medium', 'High', 'Critical']
			out = dict([(n, 0) for n in names])
			for r in range(ds.getRowCount()):
				out[names[int(ds.getValueAt(r, 0))]] = int(ds.getValueAt(r, 1))
			return {'json': {'ok': True, 'byPriority': out}}

		if cmd == 'rosterset':
			name = params.get('name', '')
			if name not in ('Operations', 'Maintenance', 'Management'):
				return {'json': {'ok': False, 'error': 'only the demo rosters can be set'}}
			res = resource('roster-config', name)
			cfg = {'users': [{'profile': 'default', 'userId': u} for u in params.get('users', '').split(',') if u]}
			system.config.replace(moduleId='ignition', typeId='roster-config', name=name, config=cfg, signature=res.getSignature(), actor='probe')
			return {'json': {'ok': True}}

		if cmd == 'dropdb':
			name = params.get('name', '')
			if not name.startswith('Test'):
				return {'json': {'ok': False, 'error': 'only Test* connections can be dropped'}}
			res = resource('database-connection', name)
			if res is not None:
				system.config.delete(moduleId='ignition', typeId='database-connection', name=name, signature=res.getSignature(), actor='probe')
			return {'json': {'ok': True}}

		if cmd == 'sql':
			name = params.get('q', '')
			if name not in QUERIES:
				return {'json': {'ok': False, 'error': 'unknown query ' + name}}
			# since, then until, for as many ? as the query has
			args = [long(params.get(k, '0')) for k in ('since', 'until')][:QUERIES[name].count('?')]
			ds = system.db.runPrepQuery(QUERIES[name], args, params.get('db', 'AlarmDemoDB'))
			return {'json': {'ok': True, 'rows': [[ds.getValueAt(r, c) if not hasattr(ds.getValueAt(r, c), 'toString') else unicode(ds.getValueAt(r, c)) for c in range(ds.getColumnCount())] for r in range(ds.getRowCount())]}}

		if cmd == 'resource':
			res = resource(params.get('type', ''), params.get('name', ''))
			if params.get('singleton', ''):
				# a singleton resource has no name segment (Edge's settings), so find it by listing the type
				found = list(system.config.getResources(moduleId='ignition', typeId=params.get('type', '')))
				res = found[0] if found else None
			if res is None:
				return {'json': {'ok': True, 'exists': False}}
			return {'json': {'ok': True, 'exists': True, 'config': plain(res.getConfig())}}

		if cmd == 'resources':
			from java.lang import Throwable as JThrowable
			try:
				names = sorted([unicode(r.getName()) for r in system.config.getResources(moduleId='ignition', typeId=params.get('type', ''))])
			except (JThrowable, Exception):
				names = None
			return {'json': {'ok': True, 'names': names}}

		if cmd == 'people':
			users = sorted([unicode(u.get('username')) for u in system.user.getUsers('default')])
			scheds = sorted([unicode(s) for s in system.user.getScheduleNames()])
			return {'json': {'ok': True, 'users': users, 'schedules': scheds}}

		if cmd == 'wipe':
			# Deletes only the demo's own named resources (and the demo's seven usernames in the default user source), and only on a gateway that holds nothing else of
			# anyone's: another tag provider, another database connection or another project is a shared gateway.
			if params.get('confirm', '') != 'wipe-the-demo':
				return {'json': {'ok': False, 'error': 'wipe needs confirm=wipe-the-demo'}}
			projects = [unicode(x) for x in system.project.getProjectNames() if unicode(x) not in ('AlarmDemo', 'AlarmDemoProbe', 'Edge')]
			providers = [unicode(r.getName()) for r in system.config.getResources(moduleId='ignition', typeId='tag-provider')]
			conns = [unicode(r.getName()) for r in system.config.getResources(moduleId='ignition', typeId='database-connection')]
			others = ['project ' + x for x in projects] + [x for x in providers if x not in ('System', 'default', 'AlarmDemo', 'edge')] + [x for x in conns if x != 'AlarmDemoDB' and not x.startswith('Test')]
			if others:
				return {'json': {'ok': False, 'error': 'refusing to wipe a gateway that also holds: ' + ', '.join(others)}}
			done = []
			for typeId, name in [('alarm-journal', 'AlarmDemo'), ('tag-provider', 'AlarmDemo')]:
				res = resource(typeId, name)
				if res is not None:
					system.config.delete(moduleId='ignition', typeId=typeId, name=name, signature=res.getSignature(), actor='probe')
					done.append(typeId + '/' + name)
			from java.lang import Thread as JThread
			for typeId in ('roster-config', 'schedule'):
				for n in (['Operations', 'Maintenance', 'Management'] if typeId == 'roster-config' else ['Day Shift', 'Afternoon Shift', 'Night Shift']):
					res = resource(typeId, n)
					if res is not None:
						system.config.delete(moduleId='ignition', typeId=typeId, name=n, signature=res.getSignature(), actor='probe')
						done.append(typeId + '/' + n)
			for u in ['jsmith', 'achen', 'rpatel', 'dwilson', 'moconnor', 'shaddad', 'tnguyen']:
				if u in [unicode(x.get('username')).lower() for x in system.user.getUsers('default')]:
					system.user.removeUser('default', u)
					done.append('user/' + u)
			res = resource('database-connection', 'AlarmDemoDB')
			if res is not None:
				system.config.delete(moduleId='ignition', typeId='database-connection', name='AlarmDemoDB', signature=res.getSignature(), actor='probe')
				done.append('database-connection/AlarmDemoDB')
			JThread.sleep(1500)
			data = File('data')
			for f in ['alarm-demo.db', 'alarm-demo.db-wal', 'alarm-demo.db-shm', 'alarm-demo-settings.json']:
				fh = File(data, f)
				if fh.exists():
					fh.delete()
					done.append('file/' + f)
			return {'json': {'ok': True, 'removed': done}}

		return {'json': {'ok': False, 'error': 'unknown cmd: %s' % cmd}}

	except:
		return {'json': {'ok': False, 'error': traceback.format_exc()}}
