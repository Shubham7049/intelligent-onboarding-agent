const STATUS_STYLES = {
  ADMIN: 'bg-purple-50 text-purple-700 border-purple-200',
  HR: 'bg-indigo-50 text-indigo-700 border-indigo-200',
  MANAGER: 'bg-amber-50 text-amber-700 border-amber-200',
  EMPLOYEE: 'bg-emerald-50 text-emerald-700 border-emerald-200',
  active: 'bg-emerald-50 text-emerald-700 border-emerald-200',
  pending_activation: 'bg-amber-50 text-amber-700 border-amber-200',
  onboarding: 'bg-indigo-50 text-indigo-700 border-indigo-200',
  probation: 'bg-amber-50 text-amber-700 border-amber-200',
  on_leave: 'bg-slate-100 text-slate-700 border-slate-200',
  inactive: 'bg-rose-50 text-rose-700 border-rose-200',
  completed: 'bg-emerald-50 text-emerald-700 border-emerald-200',
  approved: 'bg-emerald-50 text-emerald-700 border-emerald-200',
  acknowledged: 'bg-emerald-50 text-emerald-700 border-emerald-200',
  submitted: 'bg-purple-50 text-purple-700 border-purple-200',
  in_progress: 'bg-blue-50 text-blue-700 border-blue-200',
  pending: 'bg-amber-50 text-amber-700 border-amber-200',
  not_started: 'bg-slate-100 text-slate-700 border-slate-200',
  not_submitted: 'bg-slate-100 text-slate-600 border-slate-200',
  rejected: 'bg-rose-50 text-rose-700 border-rose-200',
  overdue: 'bg-rose-50 text-rose-700 border-rose-200',
  reupload_requested: 'bg-amber-50 text-amber-700 border-amber-200',
  high: 'bg-rose-50 text-rose-700 border-rose-200',
  medium: 'bg-amber-50 text-amber-700 border-amber-200',
  low: 'bg-slate-100 text-slate-600 border-slate-200',
};

export default function StatusBadge({ value }) {
  const key = String(value || '').trim();
  const normalizedKey = key.toLowerCase().replace(/[\s-]+/g, '_');
  const style =
    STATUS_STYLES[key] ||
    STATUS_STYLES[normalizedKey] ||
    'bg-slate-100 text-slate-700 border-slate-200';
  const label =
    normalizedKey === 'reupload_requested' || normalizedKey === 're_upload_requested'
      ? 'Re-upload Requested'
      : key.replace(/_/g, ' ');
  return (
    <span
      className={`inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-medium border capitalize ${style}`}
    >
      {label}
    </span>
  );
}
