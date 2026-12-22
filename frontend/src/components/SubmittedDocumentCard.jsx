import { CheckCircle2, Download, XCircle } from 'lucide-react';
import StatusBadge from './StatusBadge';

export function normalizeDocumentStatus(status) {
  const normalized = String(status || '').trim().toLowerCase().replace(/[\s-]+/g, '_');
  if (normalized === 're_upload_requested') return 'reupload_requested';
  return normalized || 'pending';
}

export function applyDocumentVerificationUpdate(prevDocs, updatedDoc, activeFilter = '') {
  if (!updatedDoc) return prevDocs;
  const normalizedStatus = normalizeDocumentStatus(updatedDoc.status);
  const next = (prevDocs || []).map((d) =>
    d.id === updatedDoc.id ? { ...d, ...updatedDoc, status: normalizedStatus } : d
  );
  const cleanFilter = activeFilter ? normalizeDocumentStatus(activeFilter) : '';
  return cleanFilter ? next.filter((d) => normalizeDocumentStatus(d.status) === cleanFilter) : next;
}

export default function SubmittedDocumentCard({
  doc,
  noteValue = '',
  onNoteChange,
  onDownload,
  onApprove,
  onReject,
  isVerifying = false,
  compact = false,
  showEmployeeMeta = true,
}) {
  const docStatus = normalizeDocumentStatus(doc?.status);
  const isPending = docStatus === 'pending';
  const isRejected = docStatus === 'rejected';
  const isReuploadRequested = docStatus === 'reupload_requested';
  const reasonOrNote = (doc?.rejection_reason || doc?.review_notes || '').trim();

  const btnTextSize = compact ? 'px-2 py-1 text-[11px]' : 'px-3 py-1.5 text-xs';
  const iconSize = compact ? 'w-3 h-3' : 'w-3.5 h-3.5';

  return (
    <div
      className={
        compact
          ? 'p-3 rounded-lg bg-slate-50 border border-slate-100 space-y-2 text-xs'
          : 'p-4 rounded-xl border border-slate-200 flex flex-col lg:flex-row lg:items-center justify-between gap-4'
      }
      data-doc-id={doc.id}
      data-doc-status={docStatus}
    >
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-2 min-w-0">
            <p className={compact ? 'font-semibold text-slate-800 truncate' : 'text-sm font-semibold text-slate-900'}>
              {doc.title}
            </p>
            <StatusBadge value={docStatus} />
          </div>
        </div>

        <p className={compact ? 'text-[11px] text-slate-500 mt-0.5' : 'text-xs text-slate-500 mt-1'}>
          {showEmployeeMeta && doc.employee_name
            ? `${doc.employee_name}${doc.employee_department ? ` (${doc.employee_department})` : ''} · Category: ${doc.doc_type} · File: ${doc.file_name}`
            : `Category: ${doc.doc_type} · File: ${doc.file_name}`}
          {doc.created_at
            ? ` · Submitted ${new Date(doc.created_at).toLocaleDateString()}`
            : ''}
        </p>

        {doc.submission_notes && (
          <p className={compact ? 'text-[11px] text-indigo-700 mt-1' : 'text-xs text-indigo-700 mt-1'}>
            Employee Submission Note: {doc.submission_notes}
          </p>
        )}

        {isRejected && reasonOrNote && (
          <p className={compact ? 'text-[11px] text-rose-700 font-medium mt-1' : 'text-xs text-rose-700 font-medium mt-1'}>
            Rejection Reason: {reasonOrNote}
          </p>
        )}

        {isRejected && (
          <p className={compact ? 'text-[11px] text-slate-500 mt-0.5' : 'text-xs text-slate-500 mt-1'}>
            Awaiting employee re-upload.
          </p>
        )}

        {isReuploadRequested && (
          <div className="mt-1 space-y-0.5">
            {reasonOrNote && (
              <p className={compact ? 'text-[11px] text-amber-800 font-medium' : 'text-xs text-amber-800 font-medium'}>
                Re-upload Reason: {reasonOrNote}
              </p>
            )}
            <p className={compact ? 'text-[11px] text-amber-700' : 'text-xs text-amber-700'}>
              Re-upload requested. Review actions will appear once a new document is submitted.
            </p>
          </div>
        )}

        {!isRejected && !isReuploadRequested && reasonOrNote && (
          <p className={compact ? 'text-[11px] text-slate-600 mt-1' : 'text-xs text-slate-600 mt-1'}>
            HR Review Notes: {reasonOrNote}
          </p>
        )}
      </div>

      <div className="flex flex-wrap items-center gap-2 shrink-0">
        <button
          type="button"
          onClick={() => onDownload(doc)}
          className={`inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-white font-medium text-slate-700 hover:bg-slate-50 ${btnTextSize}`}
        >
          <Download className={iconSize} /> Download
        </button>

        {isPending && (
          <>
            <input
              type="text"
              placeholder="Notes / rejection reason"
              aria-label={`Notes or rejection reason for ${doc.title}`}
              value={noteValue}
              disabled={isVerifying}
              onChange={(e) => onNoteChange?.(doc.id, e.target.value)}
              className={
                compact
                  ? 'px-2 py-1 rounded border border-slate-300 bg-white text-[11px] w-36 disabled:opacity-60'
                  : 'px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white text-xs w-48 disabled:opacity-60'
              }
            />
            <button
              type="button"
              disabled={isVerifying}
              onClick={() => onApprove?.(doc.id)}
              className={`inline-flex items-center gap-1 rounded-lg bg-emerald-600 hover:bg-emerald-700 disabled:opacity-60 disabled:cursor-not-allowed text-white font-medium ${btnTextSize}`}
            >
              <CheckCircle2 className={iconSize} /> {isVerifying ? 'Updating...' : 'Approve'}
            </button>
            <button
              type="button"
              disabled={isVerifying}
              onClick={() => onReject?.(doc)}
              className={`inline-flex items-center gap-1 rounded-lg bg-rose-600 hover:bg-rose-700 disabled:opacity-60 disabled:cursor-not-allowed text-white font-medium ${btnTextSize}`}
            >
              <XCircle className={iconSize} /> Reject
            </button>
          </>
        )}
      </div>
    </div>
  );
}
