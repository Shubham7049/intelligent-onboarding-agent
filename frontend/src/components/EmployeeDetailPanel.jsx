import { useMemo, useState } from 'react';
import {
  BookOpen,
  Building2,
  Calendar,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  ClipboardList,
  CreditCard,
  FileCheck2,
  History,
  Info,
  MapPin,
  ShieldCheck,
  User,
  UserCheck,
  X,
} from 'lucide-react';
import StatusBadge from './StatusBadge';
import SubmittedDocumentCard from './SubmittedDocumentCard';

const AUDIT_ACTION_LABELS = {
  CREATE_EMPLOYEE: 'Employee Created',
  UPDATE_EMPLOYEE: 'Employee Updated',
  EMPLOYEE_UPDATE_PERSONAL_INFO: 'Personal Info Updated',
  EMPLOYEE_SUBMIT_BANK_DETAILS: 'Bank Details Submitted',
  EMPLOYEE_UPLOAD_DOCUMENT: 'Document Uploaded',
  EMPLOYEE_REUPLOAD_DOCUMENT: 'Document Re-uploaded',
  VERIFY_DOCUMENT: 'Document Verification',
  HR_REVIEW_DOCUMENT: 'Document Reviewed',
  UPDATE_ONBOARDING_TASK: 'Checklist Updated',
  MANAGER_ASSIGN_TASK: 'Manager Task Assigned',
  HR_ASSIGN_TASK: 'HR Task Assigned',
  ADMIN_ASSIGN_TASK: 'Admin Task Assigned',
  EMPLOYEE_ACKNOWLEDGE_POLICY: 'Policy Acknowledged',
  USER_ACTIVATE_PASSWORD: 'Account Activated',
};

function formatAuditAction(entry) {
  if (entry?.action === 'UPDATE_EMPLOYEE' && entry?.details?.hr_changed) {
    return entry.details.hr_assigned ? 'HR Assigned / Reassigned' : 'HR Unassigned';
  }
  return AUDIT_ACTION_LABELS[entry?.action] || String(entry?.action || 'Activity').replace(/_/g, ' ');
}

function formatAuditSummary(entry) {
  const d = entry?.details || {};
  const parts = [];
  if (d.title) parts.push(d.title);
  if (d.policy_title) parts.push(d.policy_title);
  if (d.doc_type) parts.push(d.doc_type);
  if (d.status) parts.push(`Status: ${String(d.status).replace(/_/g, ' ')}`);
  if (d.reason || d.review_notes) parts.push(`Note: ${d.reason || d.review_notes}`);
  return parts.join(' · ');
}

function MissingBadge() {
  return <StatusBadge value="not_submitted" />;
}

export default function EmployeeDetailPanel({
  detail,
  isAdmin = false,
  onClose,
  onAssignHr,
  onUpdateTaskStatus,
  docNotes = {},
  onDocNoteChange,
  onDownloadDoc,
  onVerifyDocument,
  verifyingDocId = null,
}) {
  const [policyFilter, setPolicyFilter] = useState('all');
  const [openSections, setOpenSections] = useState({
    policies: true,
    checklist: true,
    documents: true,
    audit: true,
  });

  const emp = detail?.employee || {};
  const tasks = detail?.tasks || [];
  const documents = detail?.documents || [];
  const policies = detail?.policy_acknowledgements || [];
  const auditLogs = detail?.audit_logs || [];

  const stats = useMemo(() => {
    if (detail?.statistics) return detail.statistics;
    return {
      total_tasks: tasks.length,
      completed_tasks: tasks.filter((t) => t.status === 'completed').length,
      in_progress_tasks: tasks.filter((t) => t.status === 'in_progress').length,
      submitted_tasks: tasks.filter((t) => t.status === 'submitted').length,
      rejected_tasks: tasks.filter((t) => t.status === 'rejected').length,
      pending_tasks: tasks.filter((t) => t.status === 'pending').length,
      overdue_tasks: tasks.filter((t) => t.is_overdue && t.status !== 'completed').length,
      total_documents: documents.length,
      documents_pending: documents.filter((d) => String(d.status).toLowerCase() === 'pending').length,
      documents_approved: documents.filter((d) => String(d.status).toLowerCase() === 'approved').length,
      documents_rejected: documents.filter((d) => String(d.status).toLowerCase() === 'rejected').length,
      policies_total: policies.length,
      policies_acknowledged: policies.filter((p) => p.acknowledged).length,
      policies_pending: policies.filter((p) => !p.acknowledged).length,
    };
  }, [detail, tasks, documents, policies]);

  const titleCounts = useMemo(() => {
    const counts = {};
    for (const p of policies) {
      const key = String(p.title || '').trim().toLowerCase();
      counts[key] = (counts[key] || 0) + 1;
    }
    return counts;
  }, [policies]);

  const hasDuplicatePolicyTitles = useMemo(
    () => Object.values(titleCounts).some((count) => count > 1),
    [titleCounts]
  );

  const filteredPolicies = useMemo(() => {
    if (policyFilter === 'pending') return policies.filter((p) => !p.acknowledged);
    if (policyFilter === 'acknowledged') return policies.filter((p) => p.acknowledged);
    return policies;
  }, [policies, policyFilter]);

  const progress = Math.max(0, Math.min(100, Number(emp.onboarding_progress || 0)));
  const onboardingStatus =
    emp.onboarding_status ||
    (progress >= 100 ? 'completed' : progress > 0 ? 'in_progress' : 'not_started');

  const toggleSection = (key) => {
    setOpenSections((prev) => ({ ...prev, [key]: !prev[key] }));
  };

  const currentAddress = emp.current_address || emp.address || '';
  const emergencyContactDisplay = emp.emergency_contact_name
    ? `${emp.emergency_contact_name}${
        emp.emergency_contact_relationship ? ` (${emp.emergency_contact_relationship})` : ''
      }${emp.emergency_contact_phone ? ` · ${emp.emergency_contact_phone}` : ''}`
    : emp.emergency_contact || '';

  return (
    <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-sm space-y-5">
      {/* 1. Employee Overview Summary */}
      <div className="pb-5 border-b border-slate-100 space-y-4">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="space-y-1.5 min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <h3 className="text-lg font-bold text-slate-900">{emp.full_name}</h3>
              <StatusBadge value={emp.employment_status} />
              <StatusBadge value={onboardingStatus} />
              {emp.account_status && <StatusBadge value={emp.account_status} />}
            </div>
            <p className="text-xs text-slate-600">
              {emp.email}
              {emp.designation || emp.job_title
                ? ` · ${emp.designation || emp.job_title}`
                : ''}
              {emp.department ? ` (${emp.department})` : ''}
            </p>
          </div>

          <div className="flex items-center gap-2">
            {isAdmin && onAssignHr && (
              <button
                type="button"
                onClick={() => onAssignHr(emp)}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-semibold shadow-sm"
              >
                <UserCheck className="w-3.5 h-3.5" />
                {emp.hr_id ? 'Reassign HR' : 'Assign HR'}
              </button>
            )}
            <button
              type="button"
              onClick={onClose}
              className="p-1.5 rounded-lg text-slate-400 hover:text-slate-600 hover:bg-slate-100"
              aria-label="Close details"
            >
              <X className="w-4 h-4" />
            </button>
          </div>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3 text-xs">
          <div className="p-3 rounded-lg bg-slate-50 border border-slate-100">
            <p className="text-[11px] text-slate-500 flex items-center gap-1">
              <Calendar className="w-3.5 h-3.5 text-slate-400" /> Joining Date
            </p>
            <p className="font-semibold text-slate-800 mt-1">
              {emp.joining_date || emp.start_date || 'Not set'}
            </p>
          </div>
          <div className="p-3 rounded-lg bg-slate-50 border border-slate-100">
            <p className="text-[11px] text-slate-500 flex items-center gap-1">
              <ShieldCheck className="w-3.5 h-3.5 text-indigo-500" /> Assigned HR Representative
            </p>
            <p className="font-semibold text-slate-800 mt-1">
              {emp.hr_name && emp.hr_name !== 'Unassigned' ? emp.hr_name : 'Unassigned'}
            </p>
            {emp.hr_email && <p className="text-[11px] text-slate-500 truncate">{emp.hr_email}</p>}
          </div>
          <div className="p-3 rounded-lg bg-slate-50 border border-slate-100">
            <p className="text-[11px] text-slate-500 flex items-center gap-1">
              <User className="w-3.5 h-3.5 text-slate-400" /> Manager
            </p>
            <p className="font-semibold text-slate-800 mt-1">{emp.manager_name || 'Unassigned'}</p>
          </div>
          <div className="p-3 rounded-lg bg-slate-50 border border-slate-100">
            <p className="text-[11px] text-slate-500 flex items-center gap-1">
              <MapPin className="w-3.5 h-3.5 text-slate-400" /> Work Location
            </p>
            <p className="font-semibold text-slate-800 mt-1">{emp.location || 'Remote'}</p>
          </div>
        </div>

        <div className="p-3.5 rounded-lg bg-indigo-50/50 border border-indigo-100">
          <div className="flex items-center justify-between text-xs mb-1.5">
            <span className="font-semibold text-slate-700">Overall Onboarding Completion</span>
            <span className="font-bold text-indigo-700">{progress}%</span>
          </div>
          <div
            className="w-full h-2.5 rounded-full bg-slate-200 overflow-hidden"
            role="progressbar"
            aria-valuenow={progress}
            aria-valuemin={0}
            aria-valuemax={100}
            aria-label="Overall onboarding completion percentage"
          >
            <div
              className="h-full rounded-full bg-indigo-600 transition-all duration-300"
              style={{ width: `${progress}%` }}
            />
          </div>
        </div>
      </div>

      {/* 2. Onboarding Statistics */}
      <div className="p-4 rounded-xl bg-slate-50 border border-slate-200">
        <div className="flex items-center justify-between mb-3">
          <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-600">
            Onboarding Statistics
          </h4>
          {stats.overdue_tasks > 0 && (
            <span className="text-[11px] font-semibold text-rose-700 bg-rose-50 border border-rose-200 px-2 py-0.5 rounded-full">
              {stats.overdue_tasks} Overdue Task{stats.overdue_tasks === 1 ? '' : 's'}
            </span>
          )}
        </div>
        <div className="grid grid-cols-2 sm:grid-cols-5 lg:grid-cols-10 gap-2.5 text-xs">
          <div className="p-2.5 rounded-lg bg-white border border-slate-200">
            <p className="text-[10px] text-slate-500">Total Tasks</p>
            <p className="text-base font-bold text-slate-900 mt-0.5">{stats.total_tasks}</p>
          </div>
          <div className="p-2.5 rounded-lg bg-white border border-slate-200">
            <p className="text-[10px] text-slate-500">Completed</p>
            <p className="text-base font-bold text-emerald-600 mt-0.5">{stats.completed_tasks}</p>
          </div>
          <div className="p-2.5 rounded-lg bg-white border border-slate-200">
            <p className="text-[10px] text-slate-500">In Progress</p>
            <p className="text-base font-bold text-blue-600 mt-0.5">{stats.in_progress_tasks}</p>
          </div>
          <div className="p-2.5 rounded-lg bg-white border border-slate-200">
            <p className="text-[10px] text-slate-500">Pending Tasks</p>
            <p className="text-base font-bold text-amber-600 mt-0.5">{stats.pending_tasks}</p>
          </div>
          <div className="p-2.5 rounded-lg bg-white border border-slate-200">
            <p className="text-[10px] text-slate-500">Docs Submitted</p>
            <p className="text-base font-bold text-slate-900 mt-0.5">{stats.total_documents}</p>
          </div>
          <div className="p-2.5 rounded-lg bg-white border border-slate-200">
            <p className="text-[10px] text-slate-500">Docs Pending</p>
            <p className="text-base font-bold text-amber-600 mt-0.5">{stats.documents_pending}</p>
          </div>
          <div className="p-2.5 rounded-lg bg-white border border-slate-200">
            <p className="text-[10px] text-slate-500">Docs Approved</p>
            <p className="text-base font-bold text-emerald-600 mt-0.5">{stats.documents_approved}</p>
          </div>
          <div className="p-2.5 rounded-lg bg-white border border-slate-200">
            <p className="text-[10px] text-slate-500">Docs Rejected</p>
            <p className="text-base font-bold text-rose-600 mt-0.5">{stats.documents_rejected}</p>
          </div>
          <div className="p-2.5 rounded-lg bg-white border border-slate-200">
            <p className="text-[10px] text-slate-500">Policies Signed</p>
            <p className="text-base font-bold text-emerald-600 mt-0.5">
              {stats.policies_acknowledged}
            </p>
          </div>
          <div className="p-2.5 rounded-lg bg-white border border-slate-200">
            <p className="text-[10px] text-slate-500">Policies Pending</p>
            <p className="text-base font-bold text-amber-600 mt-0.5">{stats.policies_pending}</p>
          </div>
        </div>
      </div>

      {/* 3 & 4. Personal/Emergency Details & Payroll Bank Details */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4 text-xs">
        <div className="p-4 rounded-xl bg-slate-50 border border-slate-200 space-y-3">
          <div className="flex items-center gap-2">
            <User className="w-4 h-4 text-indigo-600" />
            <h4 className="font-semibold uppercase tracking-wider text-[11px] text-slate-600">
              Personal &amp; Emergency Details
            </h4>
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <p className="text-[11px] text-slate-500">Personal Email</p>
              <div className="mt-1">
                {emp.personal_email ? (
                  <p className="font-medium text-slate-800 break-all">{emp.personal_email}</p>
                ) : (
                  <MissingBadge />
                )}
              </div>
            </div>
            <div>
              <p className="text-[11px] text-slate-500">Date of Birth</p>
              <div className="mt-1">
                {emp.date_of_birth ? (
                  <p className="font-medium text-slate-800">{emp.date_of_birth}</p>
                ) : (
                  <MissingBadge />
                )}
              </div>
            </div>
            <div>
              <p className="text-[11px] text-slate-500">Phone Number</p>
              <div className="mt-1">
                {emp.phone ? (
                  <p className="font-medium text-slate-800">{emp.phone}</p>
                ) : (
                  <MissingBadge />
                )}
              </div>
            </div>
            <div>
              <p className="text-[11px] text-slate-500">Emergency Contact</p>
              <div className="mt-1">
                {emergencyContactDisplay ? (
                  <p className="font-medium text-slate-800">{emergencyContactDisplay}</p>
                ) : (
                  <MissingBadge />
                )}
              </div>
            </div>
            <div className="sm:col-span-2">
              <p className="text-[11px] text-slate-500">Current Address</p>
              <div className="mt-1">
                {currentAddress ? (
                  <p className="font-medium text-slate-800">{currentAddress}</p>
                ) : (
                  <MissingBadge />
                )}
              </div>
            </div>
            <div className="sm:col-span-2">
              <p className="text-[11px] text-slate-500">Permanent Address</p>
              <div className="mt-1">
                {emp.permanent_address ? (
                  <p className="font-medium text-slate-800">{emp.permanent_address}</p>
                ) : (
                  <MissingBadge />
                )}
              </div>
            </div>
          </div>
        </div>

        <div className="p-4 rounded-xl bg-slate-50 border border-slate-200 space-y-3">
          <div className="flex items-center gap-2">
            <CreditCard className="w-4 h-4 text-indigo-600" />
            <h4 className="font-semibold uppercase tracking-wider text-[11px] text-slate-600">
              Payroll &amp; Bank Details
            </h4>
          </div>
          {emp.bank_details ? (
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <p className="text-[11px] text-slate-500">Bank Name</p>
                <p className="font-semibold text-slate-800 mt-0.5">
                  {emp.bank_details.bank_name || <MissingBadge />}
                </p>
              </div>
              <div>
                <p className="text-[11px] text-slate-500">Account Holder Name</p>
                <p className="font-semibold text-slate-800 mt-0.5">
                  {emp.bank_details.account_holder_name || <MissingBadge />}
                </p>
              </div>
              <div>
                <p className="text-[11px] text-slate-500">Account Number (Masked)</p>
                <p className="font-mono font-semibold text-slate-800 mt-0.5">
                  {emp.bank_details.account_number_masked ||
                    (emp.bank_account_last4 ? `XXXX${emp.bank_account_last4}` : 'Masked')}
                </p>
              </div>
              <div>
                <p className="text-[11px] text-slate-500">IFSC Code</p>
                <p className="font-mono font-semibold text-slate-800 mt-0.5">
                  {emp.bank_details.ifsc_code || <MissingBadge />}
                </p>
              </div>
              {emp.bank_details.account_type && (
                <div>
                  <p className="text-[11px] text-slate-500">Account Type</p>
                  <p className="font-medium text-slate-800 mt-0.5 capitalize">
                    {emp.bank_details.account_type}
                  </p>
                </div>
              )}
              {emp.bank_details.branch_name && (
                <div>
                  <p className="text-[11px] text-slate-500">Branch</p>
                  <p className="font-medium text-slate-800 mt-0.5">
                    {emp.bank_details.branch_name}
                  </p>
                </div>
              )}
            </div>
          ) : emp.bank_name ? (
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <p className="text-[11px] text-slate-500">Bank Name</p>
                <p className="font-semibold text-slate-800 mt-0.5">{emp.bank_name}</p>
              </div>
              <div>
                <p className="text-[11px] text-slate-500">Account Number (Masked)</p>
                <p className="font-mono font-semibold text-slate-800 mt-0.5">
                  XXXX{emp.bank_account_last4 || '****'}
                </p>
              </div>
            </div>
          ) : (
            <p className="text-slate-500 py-4">Bank details not submitted yet</p>
          )}
        </div>
      </div>

      {/* 5. Policy Acknowledgements */}
      <div className="rounded-xl border border-slate-200 overflow-hidden">
        <div className="px-4 py-3 bg-slate-50 border-b border-slate-200 flex flex-wrap items-center justify-between gap-2">
          <button
            type="button"
            onClick={() => toggleSection('policies')}
            className="flex items-center gap-2 text-left"
          >
            <BookOpen className="w-4 h-4 text-indigo-600" />
            <span className="text-xs font-semibold uppercase tracking-wider text-slate-700">
              Policy Acknowledgements ({policies.length})
            </span>
            <span className="text-[11px] text-slate-500 font-normal">
              · {stats.policies_acknowledged} acknowledged · {stats.policies_pending} pending
            </span>
            {openSections.policies ? (
              <ChevronUp className="w-4 h-4 text-slate-400" />
            ) : (
              <ChevronDown className="w-4 h-4 text-slate-400" />
            )}
          </button>

          {openSections.policies && policies.length > 0 && (
            <div className="flex items-center gap-1 text-[11px]">
              {[
                { id: 'all', label: `All (${policies.length})` },
                { id: 'pending', label: `Pending (${stats.policies_pending})` },
                { id: 'acknowledged', label: `Acknowledged (${stats.policies_acknowledged})` },
              ].map((opt) => (
                <button
                  key={opt.id}
                  type="button"
                  onClick={() => setPolicyFilter(opt.id)}
                  className={`px-2.5 py-1 rounded-md font-medium transition ${
                    policyFilter === opt.id
                      ? 'bg-indigo-600 text-white'
                      : 'bg-white border border-slate-200 text-slate-600 hover:bg-slate-100'
                  }`}
                >
                  {opt.label}
                </button>
              ))}
            </div>
          )}
        </div>

        {openSections.policies && (
          <div className="p-4 space-y-3">
            {hasDuplicatePolicyTitles && (
              <div className="rounded-lg bg-amber-50/70 border border-amber-200 px-3 py-2 text-[11px] text-amber-900 flex items-start gap-2">
                <Info className="w-3.5 h-3.5 shrink-0 mt-0.5 text-amber-600" />
                <span>
                  Multiple distinct policy records share a title in the database. Each entry below
                  shows its category, source, date, and Policy ID so separate records remain clearly
                  identifiable.
                </span>
              </div>
            )}

            {filteredPolicies.length === 0 ? (
              <p className="text-xs text-slate-500">
                {policies.length === 0
                  ? 'No published company policies found.'
                  : 'No policies match the selected filter.'}
              </p>
            ) : (
              <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5 max-h-80 overflow-y-auto pr-1 text-xs">
                {filteredPolicies.map((pa) => {
                  const isRepeatedTitle =
                    titleCounts[String(pa.title || '').trim().toLowerCase()] > 1;
                  const sourceTag =
                    pa.source_type === 'pdf'
                      ? 'PDF'
                      : pa.source_type === 'seed'
                        ? 'Seeded'
                        : 'Text';
                  return (
                    <div
                      key={`${pa.policy_id}-${pa.policy_version}`}
                      className="p-3 rounded-lg bg-slate-50 border border-slate-200 flex items-start justify-between gap-2.5"
                    >
                      <div className="min-w-0">
                        <p className="font-semibold text-slate-800 truncate">
                          {pa.title}{' '}
                          <span className="font-normal text-slate-500">v{pa.policy_version}</span>
                        </p>
                        <p className="text-[11px] text-slate-500 mt-0.5">
                          {pa.category || 'General'} · {sourceTag}
                          {pa.file_name ? ` · ${pa.file_name}` : ''}
                          {isRepeatedTitle && pa.policy_id
                            ? ` · Record #${String(pa.policy_id).slice(-4)}`
                            : ''}
                          {isRepeatedTitle && pa.created_at
                            ? ` (${new Date(pa.created_at).toLocaleDateString()})`
                            : ''}
                        </p>
                        <p className="text-[11px] text-slate-600 mt-1">
                          {pa.acknowledged && pa.acknowledged_at
                            ? `Acknowledged ${new Date(pa.acknowledged_at).toLocaleString()}`
                            : 'Pending acknowledgement'}
                        </p>
                      </div>
                      <StatusBadge value={pa.acknowledged ? 'acknowledged' : 'pending'} />
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        )}
      </div>

      {/* 6 & 7. Onboarding Checklist & Submitted Employee Documents */}
      <div className="grid grid-cols-1 xl:grid-cols-2 gap-4">
        <div className="rounded-xl border border-slate-200 overflow-hidden">
          <div className="px-4 py-3 bg-slate-50 border-b border-slate-200 flex items-center justify-between">
            <button
              type="button"
              onClick={() => toggleSection('checklist')}
              className="flex items-center gap-2 text-left"
            >
              <ClipboardList className="w-4 h-4 text-indigo-600" />
              <span className="text-xs font-semibold uppercase tracking-wider text-slate-700">
                Onboarding Checklist ({tasks.length})
              </span>
              {openSections.checklist ? (
                <ChevronUp className="w-4 h-4 text-slate-400" />
              ) : (
                <ChevronDown className="w-4 h-4 text-slate-400" />
              )}
            </button>
            <span className="text-[11px] text-slate-500">
              {stats.completed_tasks}/{stats.total_tasks} completed
            </span>
          </div>

          {openSections.checklist && (
            <div className="p-4 space-y-2.5 max-h-[30rem] overflow-y-auto">
              {tasks.length === 0 ? (
                <p className="text-xs text-slate-500">No onboarding tasks assigned yet.</p>
              ) : (
                tasks.map((t) => {
                  const overdue = Boolean(t.is_overdue && t.status !== 'completed');
                  return (
                    <div
                      key={t.id}
                      className="p-3 rounded-lg bg-slate-50 border border-slate-200 space-y-2 text-xs"
                    >
                      <div className="flex flex-wrap items-start justify-between gap-2">
                        <div className="min-w-0 flex-1">
                          <div className="flex flex-wrap items-center gap-1.5">
                            <p className="font-semibold text-slate-800">{t.title}</p>
                            {t.task_origin && t.task_origin !== 'standard' && (
                              <span className="px-1.5 py-0.5 rounded bg-indigo-50 text-indigo-700 text-[10px] font-medium border border-indigo-200">
                                {t.assigned_by_name || t.task_origin.replace('_', ' ')}
                              </span>
                            )}
                          </div>
                          {t.description && (
                            <p className="text-[11px] text-slate-600 mt-1">{t.description}</p>
                          )}
                        </div>
                        <div className="flex flex-wrap items-center gap-1.5 shrink-0">
                          {overdue && <StatusBadge value="overdue" />}
                          <StatusBadge value={t.status} />
                        </div>
                      </div>

                      <div className="flex flex-wrap items-center justify-between gap-2 pt-1 border-t border-slate-200/70">
                        <div className="text-[11px] text-slate-500 space-y-0.5">
                          <p>
                            Due {t.due_date || 'N/A'}
                            {t.completed_at
                              ? ` · Completed ${new Date(t.completed_at).toLocaleDateString()}`
                              : ''}
                          </p>
                          {t.submission_notes && (
                            <p className="text-indigo-700">Employee Note: {t.submission_notes}</p>
                          )}
                        </div>

                        <select
                          value={t.status}
                          onChange={(e) => onUpdateTaskStatus?.(t.id, e.target.value)}
                          className="px-2 py-1 rounded border border-slate-300 text-[11px] bg-white"
                          aria-label={`Status for ${t.title}`}
                        >
                          <option value="pending">Pending</option>
                          <option value="in_progress">In Progress</option>
                          <option value="submitted">Submitted</option>
                          <option value="completed">Completed</option>
                          <option value="rejected">Rejected</option>
                        </select>
                      </div>
                    </div>
                  );
                })
              )}
            </div>
          )}
        </div>

        <div className="rounded-xl border border-slate-200 overflow-hidden">
          <div className="px-4 py-3 bg-slate-50 border-b border-slate-200 flex items-center justify-between">
            <button
              type="button"
              onClick={() => toggleSection('documents')}
              className="flex items-center gap-2 text-left"
            >
              <FileCheck2 className="w-4 h-4 text-indigo-600" />
              <span className="text-xs font-semibold uppercase tracking-wider text-slate-700">
                Submitted Documents ({documents.length})
              </span>
              {openSections.documents ? (
                <ChevronUp className="w-4 h-4 text-slate-400" />
              ) : (
                <ChevronDown className="w-4 h-4 text-slate-400" />
              )}
            </button>
            <span className="text-[11px] text-slate-500">
              {stats.documents_approved} approved · {stats.documents_pending} pending
            </span>
          </div>

          {openSections.documents && (
            <div className="p-4 space-y-2.5 max-h-[30rem] overflow-y-auto">
              {documents.length === 0 ? (
                <p className="text-xs text-slate-500">No documents uploaded yet.</p>
              ) : (
                documents.map((d) => (
                  <SubmittedDocumentCard
                    key={d.id}
                    doc={d}
                    noteValue={docNotes[d.id] || ''}
                    onNoteChange={onDocNoteChange}
                    onDownload={onDownloadDoc}
                    onApprove={(id) => onVerifyDocument?.(id, 'approved')}
                    onReject={(targetDoc) => onVerifyDocument?.(targetDoc.id, 'rejected')}
                    isVerifying={verifyingDocId === d.id}
                    compact
                    showEmployeeMeta={false}
                  />
                ))
              )}
            </div>
          )}
        </div>
      </div>

      {/* 8. Audit History (Recent Activity — HR/Admin read-only) */}
      {Array.isArray(detail?.audit_logs) && (
        <div className="rounded-xl border border-slate-200 overflow-hidden">
          <button
            type="button"
            onClick={() => toggleSection('audit')}
            className="w-full px-4 py-3 bg-slate-50 border-b border-slate-200 flex items-center justify-between text-left"
          >
            <div className="flex items-center gap-2">
              <History className="w-4 h-4 text-indigo-600" />
              <span className="text-xs font-semibold uppercase tracking-wider text-slate-700">
                Recent Activity &amp; Audit History ({auditLogs.length})
              </span>
            </div>
            <div className="flex items-center gap-2 text-[11px] text-slate-500">
              <span>Read-only audit trail</span>
              {openSections.audit ? (
                <ChevronUp className="w-4 h-4 text-slate-400" />
              ) : (
                <ChevronDown className="w-4 h-4 text-slate-400" />
              )}
            </div>
          </button>

          {openSections.audit && (
            <div className="p-4">
              {auditLogs.length === 0 ? (
                <p className="text-xs text-slate-500">No recorded audit activity yet.</p>
              ) : (
                <div className="divide-y divide-slate-100 max-h-64 overflow-y-auto text-xs">
                  {auditLogs.map((log) => {
                    const summary = formatAuditSummary(log);
                    return (
                      <div
                        key={log.id || `${log.action}-${log.created_at}`}
                        className="py-2.5 flex flex-wrap items-center justify-between gap-2"
                      >
                        <div className="min-w-0">
                          <div className="flex flex-wrap items-center gap-2">
                            <span className="font-semibold text-slate-800">
                              {formatAuditAction(log)}
                            </span>
                            {summary && (
                              <span className="text-slate-600 truncate max-w-md">{summary}</span>
                            )}
                          </div>
                          <p className="text-[11px] text-slate-500 mt-0.5">
                            Performed by {log.actor_email || 'System'} ({log.actor_role || 'SYSTEM'})
                          </p>
                        </div>
                        <span className="text-[11px] text-slate-500 shrink-0">
                          {log.created_at ? new Date(log.created_at).toLocaleString() : ''}
                        </span>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
