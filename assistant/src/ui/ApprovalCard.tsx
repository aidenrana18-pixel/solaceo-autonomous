import { useState } from 'react'
import { AnimatePresence, motion } from 'framer-motion'
import { useStore, type ApprovalPackage } from '../store'
import { approvePackage, rejectPackage } from '../lib/brain'

function ApprovalItem({ pkg }: { pkg: ApprovalPackage }) {
  const [showDiff, setShowDiff] = useState(false)
  const [busy, setBusy] = useState<'approve' | 'reject' | null>(null)
  const [localError, setLocalError] = useState<string | null>(null)
  const setApprovalNotice = useStore((s) => s.setApprovalNotice)

  const handleApprove = async () => {
    if (!pkg.patch_sha256 || busy) return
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
      className={`approval-card ${pkg.applicable ? '' : 'is-stale'}`}
      initial={{ opacity: 0, y: 12, scale: 0.98 }}
      animate={{ opacity: 1, y: 0, scale: 1 }}
      exit={{ opacity: 0, y: 8, scale: 0.98 }}
      transition={{ type: 'spring', stiffness: 320, damping: 28 }}
      aria-label="Owner approval request"
    >
      <header className="approval-head">
        <span className="approval-kicker">
          {pkg.applicable ? 'OWNER APPROVAL REQUIRED' : 'STALE PACKAGE'}
        </span>
        <span className="approval-val">
          MODAL: {(pkg.validation_status || 'unknown').toUpperCase()}
        </span>
      </header>

      <div className="approval-id">{pkg.package_id}</div>

      {pkg.summary && <p className="approval-summary">{pkg.summary}</p>}
      {pkg.reason && !pkg.applicable && <p className="approval-warn">{pkg.reason}</p>}

      {pkg.changed_paths.length > 0 && (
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
          disabled={!pkg.applicable || !pkg.patch_sha256 || busy !== null}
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

export function ApprovalCard() {
  const approvals = useStore((s) => s.approvals)
  const notice = useStore((s) => s.approvalNotice)
  const setNotice = useStore((s) => s.setApprovalNotice)

  if (approvals.length === 0 && !notice) return null

  return (
    <div className="approval-dock">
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
