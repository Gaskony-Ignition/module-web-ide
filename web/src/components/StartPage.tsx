/**
 * What an empty editor says instead of one line of grey text: where things are,
 * the shortcuts, and — the thing worth knowing before anyone clicks it — what
 * Run does to the gateway they are on.
 */
import { environmentText, runsOnText, useEnvironment } from '../lib/environment';
import { IconDatabase, IconFiles, IconGlobe, IconPlay, IconSearch, IconTable, IconTag } from './Icons';
import './StartPage.css';

const VIEWS = [
  { icon: <IconFiles size={16} />, name: 'Scripting', text: 'Gateway event scripts and the Project Library.' },
  { icon: <IconSearch size={16} />, name: 'Search', text: 'Find and replace across scripts, Web Dev and named-query SQL.' },
  { icon: <IconGlobe size={16} />, name: 'Web Dev', text: 'HTTP endpoints and their handlers.' },
  { icon: <IconDatabase size={16} />, name: 'Named Queries', text: 'Stored queries, their parameters and tests.' },
  { icon: <IconTag size={16} />, name: 'Tags', text: 'Browse, edit, import and export tags.' },
  { icon: <IconPlay size={16} />, name: 'Script Console', text: 'Run Jython on the gateway, line by line.' },
  { icon: <IconTable size={16} />, name: 'Query', text: 'Run SQL against a datasource and browse its tables.' },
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
        a database update or a device write really happens. Every run is recorded in the
        gateway&apos;s audit log, and Stop interrupts a run that is still going.
      </p>
    </section>
  );
}
