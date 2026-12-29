def handleTimerEvent():
	# Once per gateway start, bring a provider an earlier version made up to date (no-op after that).
	AlarmDemo.setup.tuneProvider()
	# Both sites run continuously, so switching between them in the UI is
	# instant and each always has live alarms of its own.
	AlarmDemo.sim.tick()
	AlarmDemo.simmfg.tick()
	AlarmDemo.alarms.publishLive()
