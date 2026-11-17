import { useState } from 'react'

/** The only control that can mark a hypothesis Verified. It is not rendered for anyone without the permission. */
export function VerifyButton({ canVerify, onVerify }: { canVerify: boolean; onVerify: (reason: string) => void }) {
  const [open, setOpen] = useState(false)
  const [reason, setReason] = useState('')
  if (!canVerify) return null
  if (!open) return <button onClick={() => setOpen(true)}>Verify cause</button>
  return (
    <span className="inline-form">
      <label>
        Rationale
        <input value={reason} onChange={(e) => setReason(e.target.value)} />
      </label>
      <button disabled={!reason.trim()} onClick={() => onVerify(reason)}>Confirm verification</button>
      <button className="link" onClick={() => setOpen(false)}>Cancel</button>
    </span>
  )
}
