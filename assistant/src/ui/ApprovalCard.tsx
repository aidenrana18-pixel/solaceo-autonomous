import { useState } from 'react'
import { AnimatePresence, motion } from 'framer-motion'
import { useStore, type ApprovalPackage, type BrainTelemetry } from '../store'
import { approvePackage, cancelTask, fetchTelemetry, rejectPackage } from '../lib/brain'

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
              telemetry.tasks.slice(0, 4).map((t) => (
                <div key={t.task_id} className="telemetry-row">
                  <span>
                    <code>{t.task_id}</code> · {t.status} ({t.cursor ?? 0}/{t.plan_length ?? 0})
                  </span>
                  {(t.status === 'running' || t.status === 'pending') && (
                    <button
                      type="button"
                      className="telemetry-cancel"
                      onClick={() => void cancelTask(t.task_id).catch(() => {})}
                    >
                      CANCEL
                    </button>
                  )}
                </div>
              ))
            )}
          </div>
          <ImprovementHistory history={telemetry.improvement_history} />
          <div className="telemetry-section">
            <div className="approval-label">GROUNDED MEMORY</div>
            {telemetry.memory.recent.length === 0 ? (
              <div className="telemetry-empty">No grounded entries yet.</div>
            ) : (
              telemetry.memory.recent.slice(0, 4).map((m) => (
                <div key={m.memory_id} className="telemetry-row">
                  <strong>[{m.kind}]</strong> {m.claim}
                </div>
              ))
            )}
          </div>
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
