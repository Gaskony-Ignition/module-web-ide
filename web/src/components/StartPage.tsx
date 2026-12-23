/**
 * What an empty editor says instead of one line of grey text: where things are,
 * the shortcuts, and — the thing worth knowing before anyone clicks it — what
 * Run does to the gateway they are on.
 */
import { environmentText, runsOnText, useEnvironment } from '../lib/environment';
import { IconDatabase, IconFiles, IconGlobe, IconPlay, IconSearch, IconTable, IconTag } from './Icons';
import './StartPage.css';

const VIEWS = [
  { icon: <IconFiles size={16} />, name: 'Scripting', text: 'Gateway events and the Project Library.' },
  { icon: <IconSearch size={16} />, name: 'Search', text: 'Find and replace across the project.' },
  { icon: <IconGlobe size={16} />, name: 'Web Dev', text: 'HTTP endpoints and handlers.' },
  { icon: <IconDatabase size={16} />, name: 'Named Queries', text: 'Stored queries and their tests.' },
  { icon: <IconTag size={16} />, name: 'Tags', text: 'Browse, edit, import and export tags.' },
  { icon: <IconPlay size={16} />, name: 'Script Console', text: 'Run Jython on the gateway.' },
  { icon: <IconTable size={16} />, name: 'Query', text: 'Run SQL against a datasource.' },
];

const SHORTCUTS: Array<[string, string]> = [
  ['Ctrl+P', 'Open a script by name'],
  ['Ctrl+Shift+F', 'Search the project'],
  ['Ctrl+S', 'Save'],
  ['Ctrl+B', 'Show or hide the side bar'],
  ['Ctrl+J', 'Show or hide the panel'],
  ['Ctrl+`', 'Open the terminal'],
  ['Ctrl+Enter', 'Run, in the console'],
];

export default function StartPage() {
  const env = useEnvironment();
  return (
    <section className="start-page" aria-label="Get started">
      <h2>{environmentText(env) ? `Web IDE on ${environmentText(env)}` : 'Web IDE'}</h2>
      <p className="muted">Choose a script, a named query or a tag on the left to start editing.</p>

      <div className="start-columns">
        <div>
          <h3>The bar on the left</h3>
          <ul className="start-list">
            {VIEWS.map((view) => (
              <li key={view.name}>
                <span className="start-icon">{view.icon}</span>
                <strong>{view.name}</strong> <span className="muted">{view.text}</span>
              </li>
            ))}
          </ul>
        </div>
        <div>
          <h3>Shortcuts</h3>
          <dl className="start-keys">
            {SHORTCUTS.map(([keys, what]) => (
              <div key={keys}>
                <dt><kbd>{keys}</kbd></dt>
                <dd>{what}</dd>
              </div>
            ))}
          </dl>
        </div>
      </div>

      <h3>What Run does</h3>
      <p>
        Run sends your code to <strong>{runsOnText(env)}</strong> and runs it there, in the
        selected project&apos;s scope, with the real <code>system.*</code> functions. A tag write,
        a database update or a device write really happens. If the gateway has an audit profile,
        every run is recorded in its audit log. Stop interrupts a run that is still going.
      </p>
    </section>
  );
}
