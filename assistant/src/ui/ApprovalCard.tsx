import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { AnimatePresence, motion } from 'framer-motion'
import {
  useStore,
  type ApprovalPackage,
  type BrainTaskCard,
  type BrainTelemetry,
  type GroundedMemoryEntry,
} from '../store'
import {
  approvePackage,
  cancelTask,
  correctMemory,
  fetchTelemetry,
  forgetMemory,
  inspectMemory,
  pauseTask,
  rejectPackage,
  resumeTask,
  type InspectMemoryResult,
  type MemoryScope,
} from '../lib/brain'

const MANAGED_TOPIC_PREFIXES = [
  'skill/',
  'package/',
  'benchmark/',
  'downstream/',
  'brain-cycle/',
]

function isManagedMemory(entry: Pick<GroundedMemoryEntry, 'kind' | 'topic_key'>): boolean {
  if (entry.kind === 'skill') return true
  return MANAGED_TOPIC_PREFIXES.some((prefix) => entry.topic_key.startsWith(prefix))
}

function formatBudget(task: BrainTaskCard): string | null {
  if (!task.budget) return null
  const spent = typeof task.budget.spent_usd === 'number' ? task.budget.spent_usd : 0
  const maxCost = typeof task.budget.max_cost_usd === 'number' ? `$${task.budget.max_cost_usd.toFixed(2)}` : '—'
  const stepsTaken = task.budget.steps_taken ?? 0
  const maxSteps = task.budget.max_steps ?? 0
  return `$${spent.toFixed(4)} / ${maxCost} · ${stepsTaken}/${maxSteps} steps`
}

function ApprovalItem({ pkg }: { pkg: ApprovalPackage }) {
  const [showDiff, setShowDiff] = useState(false)
  const [busy, setBusy] = useState<'approve' | 'reject' | null>(null)
  const [localError, setLocalError] = useState<string | null>(null)
  const setApprovalNotice = useStore((s) => s.setApprovalNotice)
  const canApply = pkg.applicable && !pkg.patch_truncated && !!pkg.patch_sha256

  const handleApprove = async () => {
    if (!canApply || !pkg.patch_sha256 || busy) return
    setBusy('approve')
    setLocalError(null)
    try {
      await approvePackage(pkg.package_id, pkg.patch_sha256)
      setApprovalNotice(
        `Applied ${pkg.package_id} (${pkg.changed_paths.join(', ') || 'patch'}) to the worktree.`,
      )
    } catch (err) {
      setLocalError(err instanceof Error ? err.message : 'Approval failed.')
    } finally {
      setBusy(null)
    }
  }

  const handleReject = async () => {
    if (busy) return
    setBusy('reject')
    setLocalError(null)
    try {
      await rejectPackage(pkg.package_id)
      setApprovalNotice(`Rejected ${pkg.package_id}.`)
    } catch (err) {
      setLocalError(err instanceof Error ? err.message : 'Reject failed.')
    } finally {
      setBusy(null)
    }
  }

  return (
    <motion.section
      className={`approval-card ${canApply ? '' : 'is-stale'}`}
      initial={{ opacity: 0, y: 12, scale: 0.98 }}
      animate={{ opacity: 1, y: 0, scale: 1 }}
      exit={{ opacity: 0, y: 8, scale: 0.98 }}
      transition={{ type: 'spring', stiffness: 320, damping: 28 }}
      aria-label="Owner approval request"
    >
      <header className="approval-head">
        <span className="approval-kicker">
          {canApply ? 'OWNER APPROVAL REQUIRED' : 'REVIEW ONLY'}
        </span>
        <span className="approval-val">
          {(pkg.validation_runner || 'Validation').toUpperCase()} · {(pkg.validation_status || 'unknown').toUpperCase()}
        </span>
      </header>

      <div className="approval-id">{pkg.package_id}</div>

      {pkg.summary && <p className="approval-summary">{pkg.summary}</p>}
      {pkg.patch_truncated ? (
        <p className="approval-warn">Only part of this patch fits here. Review the full package before applying it from the CLI.</p>
      ) : pkg.reason && !canApply && <p className="approval-warn">{pkg.reason}</p>}

      {pkg.changed_paths?.length > 0 && (
        <div className="approval-files">
          <span className="approval-label">FILES:</span>{' '}
          {pkg.changed_paths.join(', ')}
        </div>
      )}

      {pkg.patch_sha256 && (
        <div className="approval-hash" title={pkg.patch_sha256}>
          <span className="approval-label">SHA-256:</span>{' '}
          <code>{pkg.patch_sha256.slice(0, 16)}…{pkg.patch_sha256.slice(-8)}</code>
        </div>
      )}

      {pkg.patch && (
        <div className="approval-diff-wrap">
          <button
            type="button"
            className="approval-toggle"
            onClick={() => setShowDiff((v) => !v)}
          >
            {showDiff ? 'HIDE DIFF & RISKS' : 'INSPECT DIFF & RISKS'}
          </button>
          {showDiff && (
            <div className="approval-details">
              {pkg.rationale && <p className="approval-meta">{pkg.rationale}</p>}
              {pkg.validation_checks?.map((check, index) => (
                <div className="approval-meta" key={index}>
                  {check.name} · {check.status}
                </div>
              ))}
              <pre className="approval-diff">{pkg.patch}</pre>
              {pkg.risks && pkg.risks.length > 0 && (
                <div className="approval-meta">
                  <strong>Risks:</strong> {pkg.risks.join(' ')}
                </div>
              )}
              {pkg.rollback && (
                <div className="approval-meta">
                  <strong>Rollback:</strong> {pkg.rollback}
                </div>
              )}
            </div>
          )}
        </div>
      )}

      {localError && <div className="approval-err">{localError}</div>}

      <div className="approval-actions">
        <button
          type="button"
          className="approval-btn approval-btn-approve"
          disabled={!canApply || busy !== null}
          onClick={() => void handleApprove()}
        >
          {busy === 'approve' ? 'APPLYING…' : 'APPROVE & APPLY'}
        </button>
        <button
          type="button"
          className="approval-btn approval-btn-reject"
          disabled={busy !== null}
          onClick={() => void handleReject()}
        >
          {busy === 'reject' ? 'REJECTING…' : 'REJECT'}
        </button>
      </div>
    </motion.section>
  )
}

function TaskCardItem({ task }: { task: BrainTaskCard }) {
  const [expanded, setExpanded] = useState(false)
  const [busy, setBusy] = useState<'pause' | 'resume' | 'cancel' | null>(null)
  const [taskError, setTaskError] = useState<string | null>(null)
  const setApprovalNotice = useStore((s) => s.setApprovalNotice)

  const isBrainTask = task.task_id.startsWith('brain-')
  const canPause = isBrainTask && (task.status === 'running' || task.status === 'pending')
  const canResume = task.can_resume === true || (isBrainTask && task.status === 'interrupted')
  const canCancel = task.status === 'running' || task.status === 'pending' || task.status === 'interrupted'
  const plan = task.plan ?? []
  const stepTotal = task.plan_length ?? plan.length
  const cursor = task.cursor ?? 0
  const budgetText = formatBudget(task)

  const runAction = async (
    action: 'pause' | 'resume' | 'cancel',
    fn: () => Promise<unknown>,
    notice: string,
  ) => {
    if (busy) return
    setBusy(action)
    setTaskError(null)
    try {
      await fn()
      await fetchTelemetry().catch(() => {})
      setApprovalNotice(notice)
    } catch (err) {
      setTaskError(err instanceof Error ? err.message : `Task ${action} failed.`)
    } finally {
      setBusy(null)
    }
  }

  return (
    <div className="task-card">
      <div className="task-card-head">
        <button
          type="button"
          className="task-card-toggle"
          aria-expanded={expanded}
          onClick={() => setExpanded((v) => !v)}
        >
          <span className="task-card-id">
            <code>{task.task_id}</code>
            <span className={`task-status task-status-${task.status || 'unknown'}`}>
              {(task.status || 'unknown').toUpperCase()}
            </span>
          </span>
          <span className="task-card-progress">
            {cursor}/{stepTotal} {expanded ? '▾' : '▸'}
          </span>
        </button>
      </div>

      {task.goal && (
        <div className={`task-card-goal ${expanded ? 'is-expanded' : ''}`}>
          {task.goal}
        </div>
      )}

      <div className="task-card-meta-row">
        {task.current_step && (
          <span className="task-chip">STEP: {task.current_step}</span>
        )}
        {budgetText && <span className="task-chip">{budgetText}</span>}
      </div>

      {(canPause || canResume || canCancel) && (
        <div className="task-card-actions">
          {canPause && (
            <button
              type="button"
              className="telemetry-btn"
              disabled={busy !== null}
              onClick={() => void runAction('pause', () => pauseTask(task.task_id), `Paused ${task.task_id}.`)}
            >
              {busy === 'pause' ? 'PAUSING…' : 'PAUSE'}
            </button>
          )}
          {canResume && (
            <button
              type="button"
              className="telemetry-btn telemetry-btn-resume"
              disabled={busy !== null}
              onClick={() => void runAction('resume', () => resumeTask(task.task_id), `Resumed ${task.task_id}.`)}
            >
              {busy === 'resume' ? 'RESUMING…' : 'RESUME'}
            </button>
          )}
          {canCancel && (
            <button
              type="button"
              className="telemetry-cancel"
              disabled={busy !== null}
              onClick={() => void runAction('cancel', () => cancelTask(task.task_id), `Cancelled ${task.task_id}.`)}
            >
              {busy === 'cancel' ? 'CANCELLING…' : 'CANCEL'}
            </button>
          )}
        </div>
      )}

      {taskError && <div className="approval-err">{taskError}</div>}

      {expanded && (
        <div className="task-card-details">
          {task.next_action && (
            <div className="task-detail-line">
              <span className="approval-label">NEXT:</span> <code>{task.next_action}</code>
            </div>
          )}

          {plan.length > 0 && (
            <div className="task-detail-block">
              <div className="approval-label">PLAN STEPS</div>
              <ol className="task-plan-list">
                {plan.map((step, index) => {
                  const state = index < cursor ? 'done' : index === cursor && task.status !== 'completed' ? 'active' : 'pending'
                  return (
                    <li key={`${step}-${index}`} className={`task-plan-step is-${state}`}>
                      <span>{step}</span>
                      <span className="task-plan-state">{state.toUpperCase()}</span>
                    </li>
                  )
                })}
              </ol>
            </div>
          )}

          {task.assumptions && task.assumptions.length > 0 && (
            <div className="task-detail-block">
              <div className="approval-label">ASSUMPTIONS</div>
              <ul className="task-assumptions">
                {task.assumptions.map((item, idx) => (
                  <li key={idx}>{item}</li>
                ))}
              </ul>
            </div>
          )}

          {task.stop_conditions && task.stop_conditions.length > 0 && (
            <div className="task-detail-block">
              <div className="approval-label">STOP CONDITIONS</div>
              <div className="chip-row">
                {task.stop_conditions.map((cond, idx) => (
                  <span key={idx} className="task-chip">{cond}</span>
                ))}
              </div>
            </div>
          )}

          {task.evidence && task.evidence.length > 0 && (
            <div className="task-detail-block">
              <div className="approval-label">EVIDENCE</div>
              <div className="chip-row">
                {task.evidence.map((ev, idx) => (
                  <span key={idx} className="task-chip task-chip-evidence">{ev}</span>
                ))}
              </div>
            </div>
          )}

          {task.last_error && (
            <div className="approval-warn">Last error · {task.last_error}</div>
          )}
        </div>
      )}
    </div>
  )
}

function MemoryControls({
  telemetryMemory,
  drawerOpen,
}: {
  telemetryMemory: BrainTelemetry['memory']
  drawerOpen: boolean
}) {
  const [query, setQuery] = useState('')
  const [submittedQuery, setSubmittedQuery] = useState('')
  const [scope, setScope] = useState<MemoryScope>('research_public')
  const [includeStale, setIncludeStale] = useState(false)
  const [inspectData, setInspectData] = useState<InspectMemoryResult | null>(null)
  const [loading, setLoading] = useState(false)
  const [memError, setMemError] = useState<string | null>(null)
  const [editingId, setEditingId] = useState<string | null>(null)
  const [editClaim, setEditClaim] = useState('')
  const [editProvenance, setEditProvenance] = useState('')
  const [busyId, setBusyId] = useState<string | null>(null)
  const setApprovalNotice = useStore((s) => s.setApprovalNotice)

  const loadMemories = useCallback(async (
    nextQuery: string,
    nextScope: MemoryScope,
    nextIncludeStale: boolean,
  ) => {
    setLoading(true)
    setMemError(null)
    try {
      const result = await inspectMemory({
        query: nextQuery,
        scope: nextScope,
        limit: 20,
        includeStale: nextIncludeStale,
      })
      setInspectData(result)
    } catch (err) {
      setMemError(err instanceof Error ? err.message : 'Could not inspect memory.')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    if (!drawerOpen) return
    void loadMemories(submittedQuery, scope, includeStale)
  }, [drawerOpen, submittedQuery, scope, includeStale, telemetryMemory.count, loadMemories])

  const entries: GroundedMemoryEntry[] = inspectData
    ? inspectData.entries
    : telemetryMemory.recent.filter((entry) => entry.scope === scope)

  const handleSearch = (e: FormEvent) => {
    e.preventDefault()
    if (query === submittedQuery) {
      void loadMemories(query, scope, includeStale)
    } else {
      setSubmittedQuery(query)
    }
  }

  const startEdit = (entry: GroundedMemoryEntry) => {
    setEditingId(entry.memory_id)
    setEditClaim(entry.claim)
    setEditProvenance(entry.provenance)
    setMemError(null)
  }

  const handleCorrectSubmit = async (entry: GroundedMemoryEntry, e: FormEvent) => {
    e.preventDefault()
    if (busyId) return
    setBusyId(entry.memory_id)
    setMemError(null)
    try {
      await correctMemory({
        memoryId: entry.memory_id,
        scope: entry.scope as MemoryScope,
        claim: editClaim,
        provenance: editProvenance,
      })
      setEditingId(null)
      await Promise.all([
        loadMemories(submittedQuery, scope, includeStale),
        fetchTelemetry().catch(() => null),
      ])
      setApprovalNotice(`Corrected memory ${entry.memory_id}.`)
    } catch (err) {
      setMemError(err instanceof Error ? err.message : 'Memory correction failed.')
    } finally {
      setBusyId(null)
    }
  }

  const handleForget = async (entry: GroundedMemoryEntry) => {
    if (busyId || isManagedMemory(entry)) return
    setBusyId(entry.memory_id)
    setMemError(null)
    try {
      await forgetMemory({
        memoryId: entry.memory_id,
        scope: entry.scope as MemoryScope,
      })
      if (editingId === entry.memory_id) setEditingId(null)
      await Promise.all([
        loadMemories(submittedQuery, scope, includeStale),
        fetchTelemetry().catch(() => null),
      ])
      setApprovalNotice(`Forgot memory ${entry.memory_id}.`)
    } catch (err) {
      setMemError(err instanceof Error ? err.message : 'Memory forget failed.')
    } finally {
      setBusyId(null)
    }
  }

  return (
    <div className="telemetry-section">
      <div className="approval-label">GROUNDED MEMORY CONTROLS</div>
      <form className="memory-filter-bar" onSubmit={handleSearch}>
        <input
          type="search"
          className="memory-input"
          value={query}
          placeholder="Search claims or topics…"
          aria-label="Search grounded memory"
          onKeyDown={(e) => e.stopPropagation()}
          onChange={(e) => {
            const val = e.target.value
            setQuery(val)
            if (val === '') setSubmittedQuery('')
          }}
        />
        <select
          className="memory-select"
          value={scope}
          aria-label="Memory scope"
          onKeyDown={(e) => e.stopPropagation()}
          onChange={(e) => setScope(e.target.value as MemoryScope)}
        >
          <option value="research_public">research_public</option>
          <option value="research_internal">research_internal</option>
        </select>
        <button type="submit" className="telemetry-btn" disabled={loading}>
          {loading ? '…' : 'SEARCH'}
        </button>
      </form>
      <label className="memory-stale-toggle">
        <input
          type="checkbox"
          checked={includeStale}
          onChange={(e) => setIncludeStale(e.target.checked)}
        />
        <span>Include superseded &amp; expired</span>
      </label>

      {memError && <div className="approval-err">{memError}</div>}

      {entries.length === 0 ? (
        <div className="telemetry-empty">No grounded entries match this scope/filter.</div>
      ) : (
        <div className="memory-list">
          {entries.map((entry) => {
            const managed = isManagedMemory(entry)
            const status = entry.effective_status ?? entry.status
            const canCorrect = !managed && (status === 'active' || status === 'conflicted')
            const isEditing = editingId === entry.memory_id
            const entryBusy = busyId === entry.memory_id

            return (
              <div key={entry.memory_id} className="memory-entry">
                <div className="chip-row">
                  <span className="task-chip">{entry.kind}</span>
                  <span className="task-chip">{entry.scope}</span>
                  <span className={`task-chip memory-status-${status}`}>{status}</span>
                  {managed && <span className="task-chip memory-managed">MANAGED · READ-ONLY</span>}
                </div>
                <div className="memory-claim">{entry.claim}</div>
                <div className="memory-meta">
                  <code title={entry.topic_key}>{entry.topic_key}</code>
                  <span className="task-chip memory-provenance" title={entry.provenance}>
                    PROV: {entry.provenance}
                  </span>
                </div>

                {!managed && (
                  <div className="memory-actions">
                    <span className="memory-id">{entry.memory_id}</span>
                    <div className="memory-action-btns">
                      {canCorrect && (
                        <button
                          type="button"
                          className="telemetry-btn"
                          disabled={busyId !== null}
                          onClick={() => (isEditing ? setEditingId(null) : startEdit(entry))}
                        >
                          {isEditing ? 'CLOSE' : 'CORRECT'}
                        </button>
                      )}
                      <button
                        type="button"
                        className="telemetry-cancel"
                        disabled={busyId !== null}
                        onClick={() => void handleForget(entry)}
                      >
                        {entryBusy ? 'WORKING…' : 'FORGET'}
                      </button>
                    </div>
                  </div>
                )}

                {isEditing && (
                  <form className="memory-correct-form" onSubmit={(e) => void handleCorrectSubmit(entry, e)}>
                    <label className="memory-form-label">
                      <span>Corrected claim</span>
                      <textarea
                        className="memory-textarea"
                        rows={2}
                        minLength={3}
                        maxLength={1500}
                        required
                        value={editClaim}
                        onKeyDown={(e) => e.stopPropagation()}
                        onChange={(e) => setEditClaim(e.target.value)}
                      />
                    </label>
                    <label className="memory-form-label">
                      <span>Provenance</span>
                      <input
                        type="text"
                        className="memory-input"
                        minLength={3}
                        maxLength={500}
                        required
                        value={editProvenance}
                        onKeyDown={(e) => e.stopPropagation()}
                        onChange={(e) => setEditProvenance(e.target.value)}
                      />
                    </label>
                    <div className="memory-action-btns">
                      <button
                        type="submit"
                        className="telemetry-btn telemetry-btn-resume"
                        disabled={entryBusy}
                      >
                        {entryBusy ? 'SAVING…' : 'SAVE CORRECTION'}
                      </button>
                      <button
                        type="button"
                        className="telemetry-btn"
                        disabled={entryBusy}
                        onClick={() => setEditingId(null)}
                      >
                        CANCEL
                      </button>
                    </div>
                  </form>
                )}
              </div>
            )
          })}
        </div>
      )}
    </div>
  )
}

function ImprovementHistory({ history }: { history: BrainTelemetry['improvement_history'] }) {
  if (!history) return null
  return (
    <section className="telemetry-section" aria-label="Improvement history">
      <div className="approval-label">IMPROVEMENT HISTORY</div>
      {history.length === 0 && <div className="telemetry-empty">No improvement runs yet.</div>}
      {history.slice(0, 5).map((run) => {
        const updated = new Date(run.updated_utc)
        return (
          <div className="telemetry-run" key={run.task_id}>
            <div className="telemetry-row">
              <strong>{run.status.replaceAll('_', ' ')}</strong>
              {Number.isFinite(updated.valueOf()) && (
                <time dateTime={run.updated_utc}>{updated.toLocaleString()}</time>
              )}
            </div>
            <code>{run.task_id}</code>
            <div>
              {run.attempts} {run.attempts === 1 ? 'attempt' : 'attempts'} ·{' '}
              {run.spent_usd === null ? 'Cost unavailable' : `US$${run.spent_usd.toFixed(5)}`}
            </div>
            {run.failed_checks.length > 0 && (
              <div className="approval-warn">Failed checks · {run.failed_checks.join(', ')}</div>
            )}
          </div>
        )
      })}
    </section>
  )
}

export function ApprovalCard() {
  const [showTelemetry, setShowTelemetry] = useState(false)
  const approvals = useStore((s) => s.approvals)
  const notice = useStore((s) => s.approvalNotice)
  const telemetry = useStore((s) => s.telemetry)
  const setNotice = useStore((s) => s.setApprovalNotice)

  return (
    <div className="approval-dock">
      <div className="telemetry-bar">
        <button
          type="button"
          className="approval-toggle"
          onClick={() => {
            if (!showTelemetry) void fetchTelemetry().catch(() => {})
            setShowTelemetry((v) => !v)
          }}
        >
          {showTelemetry
            ? 'HIDE MEMORY & TASKS'
            : `MEMORY (${telemetry?.memory.count ?? 0}) · TASKS (${telemetry?.tasks.length ?? 0})`}
        </button>
      </div>
      {showTelemetry && telemetry && (
        <section className="approval-card telemetry-card" aria-label="Brain memory and tasks">
          <div className="approval-head">
            <span className="approval-kicker">DURABLE TASKS & GROUNDED MEMORY</span>
            <span className="approval-val">
              SKILLS: {telemetry.memory.skills_count} ({telemetry.memory.pruned_skills_count ?? 0} pruned)
            </span>
          </div>
          {telemetry.memory.has_conflicts && (
            <div className="approval-warn">
              Memory conflicts detected: {telemetry.memory.conflicts.length}
            </div>
          )}
          <div className="telemetry-section">
            <div className="approval-label">RECENT TASKS</div>
            {telemetry.tasks.length === 0 ? (
              <div className="telemetry-empty">No persisted tasks yet.</div>
            ) : (
              telemetry.tasks.slice(0, 5).map((t) => (
                <TaskCardItem key={t.task_id} task={t} />
              ))
            )}
          </div>
          <ImprovementHistory history={telemetry.improvement_history} />
          <MemoryControls telemetryMemory={telemetry.memory} drawerOpen={showTelemetry} />
        </section>
      )}
      <AnimatePresence>
        {notice && (
          <motion.div
            key="notice"
            className="approval-notice"
            initial={{ opacity: 0, y: 8 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0 }}
          >
            <span>{notice}</span>
            <button
              type="button"
              className="approval-notice-close"
              onClick={() => setNotice(null)}
              aria-label="Dismiss notice"
            >
              ×
            </button>
          </motion.div>
        )}
        {approvals.map((pkg) => (
          <ApprovalItem key={pkg.package_id} pkg={pkg} />
        ))}
      </AnimatePresence>
    </div>
  )
}
