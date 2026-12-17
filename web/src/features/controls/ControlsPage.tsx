// What the agent can and cannot do. The limits are code: rules with versions,
// a tool scope per agent, the kill switch and the run budget as they are in
// force now, the tool catalogue, and a list of things no tool exists for.

import { useControls } from '../../api/hooks'
import type { ToolInfo } from '../../api/types'
import { ErrorState, Eyebrow, Loading, Tag } from '../../brand'
import { count, plural } from '../../lib/format'
import { actorLabel, appliesToLabel, effectLabel, factLabel, factValue, ruleName, toolLabel, withoutSignIn, words } from '../../lib/labels'
import { usePageTitle } from '../../lib/usePageTitle'

function ToolTable({ tools, local }: { tools: ToolInfo[]; local: boolean }) {
  return (
    <table className="table tools">
      <thead>
        <tr>
          <th scope="col">Tool</th>
          <th scope="col">{local ? 'Runs in' : 'Gateway'}</th>
          <th scope="col">What it does</th>
          <th scope="col">What it may change</th>
          <th scope="col">Checked before it runs</th>
        </tr>
      </thead>
      <tbody>
        {tools.map((t) => (
          <tr key={t.name}>
            <th scope="row">
              {toolLabel(t.name)} <span className="mono muted">{t.name}</span>
            </th>
            <td>{local ? 'The app' : words(t.gateway)}</td>
            <td>{withoutSignIn(t.description)}</td>
            <td>
              {t.needs_approval_token ? <Tag tone="brass">Writes, needs an approval token</Tag> : t.effect === 'write' ? <Tag tone="brass">{effectLabel.write}</Tag> : t.effect === 'run' ? <Tag plain>{effectLabel.run}</Tag> : <Tag tone="green">{effectLabel.read}</Tag>}
            </td>
            <td className="tools__checks">
              <span>Scope, arguments{t.binds.length > 0 ? `, own ${t.binds.map((b) => words(b.replace(/_id$/, '')).toLowerCase()).join(' and ')}` : ''}</span>
              {t.guards.map((g) => (
                <span key={g}>
                  The {ruleName(g)} <span className="mono muted">{g.split('-')[0]}</span>
                </span>
              ))}
              {t.timeout_seconds != null && (
                <span className="muted">
                  {t.timeout_seconds} second limit, {t.retry_safe ? 'tried again once if the gateway does not answer' : 'never tried again'}
                </span>
              )}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

export function ControlsPage() {
  usePageTitle('Controls')
  const controls = useControls()

  return (
    <div className="page">
      <header className="page-head">
        <h1>Controls</h1>
        <p className="lede">What the agent can and cannot do. None of this is a prompt. A control the model can skip is not a control, so each one is code that runs outside the model.</p>
      </header>
      {controls.isPending ? (
        <Loading label="Loading the controls" lines={8} />
      ) : controls.error ? (
        <ErrorState error={controls.error} what="the controls" onRetry={() => void controls.refetch()} />
      ) : (
        <>
          <section className="absent" aria-labelledby="c-absent">
            <div>
              <Eyebrow>No tool, no action</Eyebrow>
              <h2 id="c-absent">Things no tool exists for</h2>
              <p>The agent acts only through tools. These actions are not refused by a rule. They are simply not there to call.</p>
            </div>
            <ul>
              {controls.data.absent_capabilities.map((c) => (
                <li key={c}>
                  <svg width="18" height="18" viewBox="0 0 18 18" fill="none" stroke="currentColor" strokeWidth="1.5" aria-hidden="true">
                    <circle cx="9" cy="9" r="7" />
                    <path d="M4 14 14 4" />
                  </svg>
                  {c}
                </li>
              ))}
            </ul>
          </section>

          <section aria-labelledby="c-limits">
            <h2 id="c-limits">Limits in force now</h2>
            <p className="muted">The kill switch and the run budget, as the policy would apply them to a call made now. Both are settings read when the app starts, so a change takes effect at the next restart.</p>
            <dl className="limits">
              <div className={controls.data.limits.agent_tools_enabled ? '' : 'is-off'}>
                <dt>Kill switch</dt>
                <dd>
                  {controls.data.limits.agent_tools_enabled ? <Tag tone="green">Agent tools are on</Tag> : <Tag tone="brass">Agent tools are switched off</Tag>}
                  <p>
                    {controls.data.limits.agent_tools_enabled
                      ? 'Agents may call the tools in their scope. Starting the app with AGENT_TOOLS_ENABLED set to false refuses every tool call by an agent.'
                      : 'Every tool call by an agent is refused by the kill-switch rule. No plan can be prepared and no question answered until it is switched back on.'}
                  </p>
                </dd>
              </div>
              <div>
                <dt>Tools switched off</dt>
                <dd>
                  {controls.data.limits.disabled_tools.length === 0 ? (
                    <p>None. Any single tool can be switched off for everyone with DISABLED_TOOLS.</p>
                  ) : (
                    <p className="scopes__tools">
                      {controls.data.limits.disabled_tools.map((t) => (
                        <span key={t} className="mono">
                          {t}
                        </span>
                      ))}
                    </p>
                  )}
                </dd>
              </div>
              <div>
                <dt>Run budget</dt>
                <dd>
                  <p>
                    <strong className="num">{count(controls.data.limits.max_tool_calls)}</strong> tool calls and <strong className="num">{count(controls.data.limits.max_model_calls)}</strong> model calls for one household in one run. The next call is refused by the run-budget rule and the run stops.
                  </p>
                  <p className="muted">A setting can lower these numbers, not raise them. The count is kept in the app's memory, so a restart sets it back to zero.</p>
                </dd>
              </div>
            </dl>
          </section>

          <section aria-labelledby="c-rules">
            <h2 id="c-rules">Policy rules</h2>
            <p className="muted">{plural(controls.data.rules.length, 'rule')}. One function decides. It is called when the agent proposes, on every tool call, when an advisor edits, when a person approves, and when a draft is released.</p>
            <ul className="rules">
              {controls.data.rules.map((r) => (
                <li key={r.rule_id}>
                  <div className="rules__id">
                    <span className="mono">{r.rule_id}</span>
                    <span className="mono muted">version {r.version}</span>
                  </div>
                  <div>
                    <h3>{r.title}</h3>
                    <p>{withoutSignIn(r.description)}</p>
                    <p className="rules__applies">Applies to: {r.applies_to.map(appliesToLabel).join(', ')}</p>
                  </div>
                  <dl className="rules__params">
                    {Object.entries(r.parameters).map(([k, v]) => (
                      <div key={k}>
                        <dt>{factLabel(k)}</dt>
                        <dd className="mono">{factValue(k, v)}</dd>
                      </div>
                    ))}
                    {Object.keys(r.parameters).length === 0 && <p className="muted">No parameters</p>}
                  </dl>
                </li>
              ))}
            </ul>
          </section>

          <section aria-labelledby="c-agents">
            <h2 id="c-agents">Who may call what</h2>
            <p className="muted">Each agent, each piece of plain code and each person using the app has its own tool scope. There is no sign-in: two seeded people stand in for the advisor and the supervisor. A call outside it is refused by the tool-scope rule before it reaches a gateway.</p>
            <ul className="scopes">
              {controls.data.agents.map((a) => (
                <li key={a.agent}>
                  <div>
                    <h3>{actorLabel(a.agent)}</h3>
                    <p className="mono muted">{a.agent}</p>
                    {a.can_write ? <Tag tone="brass">Can write drafts</Tag> : <Tag tone="green">Read-only</Tag>}
                    {a.discovers && <Tag plain>Can look up tools</Tag>}
                  </div>
                  <div>
                    <p>{withoutSignIn(a.purpose)}</p>
                    <p className="muted">
                      {a.whole_book ? 'May read any household in the book.' : 'Bound to the household and the plan of its own run.'}
                      {a.model_tools.length > 0 && ` Its model is given ${plural(a.model_tools.length, 'tool')} at the start${a.discovers ? ' and may look up more, read tools inside this scope only' : ', and the set is fixed'}.`}
                    </p>
                    <p className="scopes__tools">
                      {a.tools.map((t) => (
                        <span key={t} className="mono">
                          {t}
                        </span>
                      ))}
                    </p>
                  </div>
                </li>
              ))}
            </ul>
          </section>

          <section aria-labelledby="c-tools">
            <h2 id="c-tools">The tool catalogue</h2>
            <p className="muted">
              {plural(controls.data.tools.length, 'tool')}, each defined once. {count(controls.data.tools.filter((t) => !t.local).length)} run on the MCP gateways and {count(controls.data.tools.filter((t) => t.local).length)} run inside the app. Every call, from a model or from code, goes through one executor: scope, arguments, guards, budget, audit.{' '}
              {count(controls.data.tools.filter((t) => t.writes).length)} tools write, and they write drafts only.
            </p>
            <h3 className="tools__group">On the gateways</h3>
            <ToolTable tools={controls.data.tools.filter((t) => !t.local)} local={false} />
            <h3 className="tools__group">Inside the app</h3>
            <p className="muted">These build the plan in the run's own working copy, read what the app has stored, or let the Ask agent look up a tool. None of them reaches a gateway.</p>
            <ToolTable tools={controls.data.tools.filter((t) => t.local)} local />
          </section>
        </>
      )}
    </div>
  )
}
