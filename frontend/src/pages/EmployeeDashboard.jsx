import { useCallback, useEffect, useState } from 'react';
import {
  Bell,
  BookOpen,
  Bot,
  CheckCircle2,
  ClipboardList,
  Download,
  FileUp,
  Landmark,
  LayoutDashboard,
  RefreshCw,
  Save,
  ShieldAlert,
  UserCheck,
} from 'lucide-react';
import apiClient, { extractErrorMessage } from '../api/client';
import AIAssistantPanel from '../components/AIAssistantPanel';
import BankDetailsFormPanel from '../components/BankDetailsFormPanel';
import Layout from '../components/Layout';
import LoadingState from '../components/LoadingState';
import PersonalInfoFormPanel from '../components/PersonalInfoFormPanel';
import StatCard from '../components/StatCard';
import StatusBadge from '../components/StatusBadge';

const NAV_ITEMS = [
  { id: 'overview', label: 'My Onboarding', icon: LayoutDashboard },
  { id: 'profile', label: 'Personal & Bank Info', icon: UserCheck },
  { id: 'tasks', label: 'Onboarding Checklist', icon: ClipboardList },
  { id: 'documents', label: 'Document Upload', icon: FileUp },
  { id: 'policies', label: 'Company Policies', icon: BookOpen },
  { id: 'assistant', label: 'AI Assistant', icon: Bot },
];

export default function EmployeeDashboard() {
  const [activeTab, setActiveTab] = useState('overview');
  const [dashboard, setDashboard] = useState(null);
  const [tasks, setTasks] = useState([]);
  const [documents, setDocuments] = useState([]);
  const [notifications, setNotifications] = useState([]);
  const [policies, setPolicies] = useState([]);
  const [policySummary, setPolicySummary] = useState({ total: 0, acknowledged: 0, pending: 0, all_acknowledged: false });
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [feedback, setFeedback] = useState('');

  // Task submission notes
  const [taskNotes, setTaskNotes] = useState({});
  const [savingNoteId, setSavingNoteId] = useState('');

  // Document upload / re-upload state (supports multiple certificates)
  const [docTitle, setDocTitle] = useState('');
  const [docType, setDocType] = useState('Identity Proof');
  const [replaceDocId, setReplaceDocId] = useState(null);
  const [docFiles, setDocFiles] = useState([]);
  const [docSubmissionNote, setDocSubmissionNote] = useState('');
  const [uploading, setUploading] = useState(false);

  // Policy acknowledgement state
  const [policyChecked, setPolicyChecked] = useState({});
  const [policyNotes, setPolicyNotes] = useState({});
  const [acknowledgingId, setAcknowledgingId] = useState('');

  const loadData = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const [dashRes, taskRes, docRes, notifRes, polRes] = await Promise.all([
        apiClient.get('/employee/dashboard'),
        apiClient.get('/onboarding/my-tasks'),
        apiClient.get('/documents/my-documents'),
        apiClient.get('/notifications'),
        apiClient.get('/employee/policies'),
      ]);
      setDashboard(dashRes.data);
      const loadedTasks = taskRes.data.tasks || [];
      setTasks(loadedTasks);
      setTaskNotes((prev) => {
        const next = { ...prev };
        for (const t of loadedTasks) {
          if (next[t.id] === undefined && t.submission_notes) {
            next[t.id] = t.submission_notes;
          }
        }
        return next;
      });
      setDocuments(docRes.data.documents || []);
      setNotifications(notifRes.data.notifications || []);
      setPolicies(polRes.data.policies || []);
      if (polRes.data.acknowledgement_summary) {
        setPolicySummary(polRes.data.acknowledgement_summary);
      }
    } catch (err) {
      setError(extractErrorMessage(err, 'Failed to load onboarding workspace.'));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadData();
  }, [loadData]);

  const handleTaskStatusChange = async (taskId, newStatus) => {
    setError('');
    setFeedback('');
    try {
      await apiClient.put(`/onboarding/tasks/${taskId}`, {
        status: newStatus,
        submission_notes: taskNotes[taskId] || undefined,
      });
      setFeedback(`Task updated to "${newStatus.replace('_', ' ')}".`);
      await loadData();
    } catch (err) {
      setError(extractErrorMessage(err, 'Failed to update task status.'));
    }
  };

  const handleSaveTaskNote = async (taskId) => {
    setSavingNoteId(taskId);
    setError('');
    setFeedback('');
    try {
      await apiClient.put(`/onboarding/tasks/${taskId}/notes`, {
        submission_notes: taskNotes[taskId] || '',
      });
      setFeedback('Submission note saved for HR review.');
      await loadData();
    } catch (err) {
      setError(extractErrorMessage(err, 'Failed to save submission note.'));
    } finally {
      setSavingNoteId('');
    }
  };

  const handleUploadDocument = async (e) => {
    e.preventDefault();
    if (!docFiles || docFiles.length === 0) return;
    setUploading(true);
    setError('');
    setFeedback('');
    try {
      const filesToSend = replaceDocId ? [docFiles[0]] : Array.from(docFiles);
      for (let i = 0; i < filesToSend.length; i += 1) {
        const f = filesToSend[i];
        const baseName = f.name.replace(/\.[^/.]+$/, '');
        const resolvedTitle =
          filesToSend.length === 1
            ? (docTitle.trim() || baseName || docType)
            : docTitle.trim()
              ? `${docTitle.trim()} — ${baseName}`
              : baseName || `${docType} ${i + 1}`;
        const formData = new FormData();
        formData.append('title', resolvedTitle);
        formData.append('doc_type', docType);
        if (replaceDocId) {
          formData.append('replace_document_id', replaceDocId);
        }
        if (docSubmissionNote.trim()) {
          formData.append('submission_notes', docSubmissionNote.trim());
        }
        formData.append('file', f);
        await apiClient.post('/documents/upload', formData);
      }
      setFeedback(
        replaceDocId
          ? `Re-uploaded "${docTitle || docType}" for HR verification.`
          : filesToSend.length > 1
            ? `Uploaded ${filesToSend.length} "${docType}" documents for individual HR verification.`
            : `Uploaded "${docTitle || docFiles[0].name}" for HR verification.`
      );
      setDocTitle('');
      setReplaceDocId(null);
      setDocFiles([]);
      setDocSubmissionNote('');
      await loadData();
    } catch (err) {
      setError(extractErrorMessage(err, 'Document upload failed.'));
    } finally {
      setUploading(false);
    }
  };

  const startReupload = (doc) => {
    setReplaceDocId(doc.id);
    setDocTitle(doc.title);
    setDocType(doc.doc_type);
    setDocSubmissionNote(doc.submission_notes || '');
    setActiveTab('documents');
  };

  const openWorkflowForTask = (task) => {
    if (task.task_type === 'personal_info' || task.task_type === 'bank_details') {
      setActiveTab('profile');
      return;
    }
    if (task.task_type === 'policy_ack') {
      setActiveTab('policies');
      return;
    }
    setReplaceDocId(null);
    setDocTitle(task.doc_type === 'Educational Certificates' ? '' : (task.doc_type || task.title));
    setDocType(task.doc_type || 'Identity Proof');
    setActiveTab('documents');
  };

  const handleAcknowledgePolicy = async (policy) => {
    if (!policyChecked[policy.id]) {
      setError('Please check the confirmation box before acknowledging this policy.');
      return;
    }
    setAcknowledgingId(policy.id);
    setError('');
    setFeedback('');
    try {
      await apiClient.post('/employee/policies/acknowledge', {
        policy_id: policy.id,
        acknowledged: true,
        submission_notes: (policyNotes[policy.id] || '').trim() || undefined,
      });
      setFeedback(`Acknowledged "${policy.title}" (v${policy.version || 1}).`);
      await loadData();
    } catch (err) {
      setError(extractErrorMessage(err, 'Failed to acknowledge policy.'));
    } finally {
      setAcknowledgingId('');
    }
  };

  const handleDownloadOwnDoc = async (doc) => {
    try {
      const response = await apiClient.get(`/documents/${doc.id}/download`, {
        responseType: 'blob',
      });
      const url = window.URL.createObjectURL(new Blob([response.data]));
      const link = document.createElement('a');
      link.href = url;
      link.setAttribute('download', doc.file_name || 'document');
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.URL.revokeObjectURL(url);
    } catch (err) {
      setError(extractErrorMessage(err, 'Could not download document.'));
    }
  };

  const handleMarkNotificationRead = async (notifId) => {
    try {
      await apiClient.put(`/notifications/${notifId}/read`);
      await loadData();
    } catch {
      // ignore
    }
  };

  const handleMarkAllNotificationsRead = async () => {
    try {
      await apiClient.put('/notifications/read-all');
      await loadData();
    } catch {
      // ignore
    }
  };

  const personalTask = tasks.find((t) => t.task_type === 'personal_info');
  const bankTask = tasks.find((t) => t.task_type === 'bank_details');
  const bankDocs = documents.filter((d) =>
    ['bank details', 'bank proof', 'cancelled cheque', 'bank passbook'].includes(
      String(d.doc_type || '').toLowerCase()
    )
  );

  return (
    <Layout
      title="Employee Onboarding Portal"
      subtitle="Complete your onboarding checklist, bank details, verification documents, and policy acknowledgements"
      navItems={NAV_ITEMS}
      activeTab={activeTab}
      onTabChange={setActiveTab}
    >
      {error && (
        <div className="mb-4 rounded-lg bg-rose-50 border border-rose-200 px-4 py-3 text-sm text-rose-700">
          {error}
        </div>
      )}
      {feedback && (
        <div className="mb-4 rounded-lg bg-emerald-50 border border-emerald-200 px-4 py-3 text-sm text-emerald-700 flex items-center gap-2">
          <CheckCircle2 className="w-4 h-4 shrink-0" />
          <span>{feedback}</span>
        </div>
      )}

      {loading && !dashboard ? (
        <LoadingState message="Loading your onboarding portal..." />
      ) : activeTab === 'overview' && dashboard ? (
        <div className="space-y-6">
          <div className="bg-white rounded-xl border border-slate-200 p-6 shadow-sm">
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
              <div>
                <p className="text-xs font-semibold uppercase tracking-wider text-indigo-600">
                  Welcome Aboard
                </p>
                <h2 className="text-xl font-bold text-slate-900 mt-1">
                  Welcome, {dashboard.employee.full_name}!
                </h2>
                <p className="text-sm text-slate-600">
                  {dashboard.employee.designation || dashboard.employee.job_title} ·{' '}
                  {dashboard.employee.department} · {dashboard.employee.location}
                </p>
                <p className="text-xs text-slate-500 mt-1">
                  Joining Date: {dashboard.employee.joining_date || dashboard.employee.start_date} ·
                  Manager: {dashboard.manager ? dashboard.manager.full_name : 'Unassigned'}
                </p>
              </div>
              <div className="sm:text-right">
                <p className="text-xs text-slate-500">Onboarding Progress (From Tasks)</p>
                <p className="text-3xl font-bold text-indigo-600">
                  {dashboard.employee.onboarding_progress}%
                </p>
                <StatusBadge value={dashboard.employee.onboarding_status} />
              </div>
            </div>
            <div className="mt-4 h-3 rounded-full bg-slate-100 overflow-hidden">
              <div
                className="h-full bg-indigo-600 rounded-full transition-all"
                style={{ width: `${dashboard.employee.onboarding_progress}%` }}
              />
            </div>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-4 gap-4">
            <StatCard
              title="Checklist Tasks"
              value={`${dashboard.task_summary.completed}/${dashboard.task_summary.total}`}
              subtitle={`${dashboard.task_summary.total - dashboard.task_summary.completed} remaining`}
              icon={ClipboardList}
              accent="indigo"
            />
            <StatCard
              title="Verified Documents"
              value={`${dashboard.document_summary.approved}/${dashboard.document_summary.total}`}
              subtitle={`${dashboard.document_summary.pending} pending · ${dashboard.document_summary.rejected} rejected`}
              icon={FileUp}
              accent="emerald"
            />
            <StatCard
              title="Policy Acknowledgements"
              value={`${policySummary.acknowledged}/${policySummary.total}`}
              subtitle={policySummary.all_acknowledged ? 'All policies signed' : `${policySummary.pending} pending`}
              icon={BookOpen}
              accent="indigo"
            />
            <StatCard
              title="Unread Notifications"
              value={notifications.filter((n) => !n.is_read).length}
              subtitle={`${notifications.length} total notifications`}
              icon={Bell}
              accent="amber"
            />
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
            <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-sm space-y-4">
              <div className="flex items-center justify-between">
                <h3 className="text-sm font-semibold text-slate-900">Profile &amp; Payroll Summary</h3>
                <button
                  type="button"
                  onClick={() => setActiveTab('profile')}
                  className="text-xs font-semibold text-indigo-600 hover:text-indigo-700"
                >
                  Open Forms →
                </button>
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs">
                <div className="p-3 rounded-lg bg-slate-50 border border-slate-100 space-y-1">
                  <p className="font-semibold text-slate-700 flex items-center gap-1.5">
                    <UserCheck className="w-3.5 h-3.5 text-indigo-600" /> Personal Info
                  </p>
                  <p className="text-slate-600">
                    Email: {dashboard.employee.personal_email || 'Not provided'}
                  </p>
                  <p className="text-slate-600">Phone: {dashboard.employee.phone || 'Not provided'}</p>
                  <p className="text-slate-600">
                    DOB: {dashboard.employee.date_of_birth || 'Not provided'}
                  </p>
                </div>
                <div className="p-3 rounded-lg bg-slate-50 border border-slate-100 space-y-1">
                  <p className="font-semibold text-slate-700 flex items-center gap-1.5">
                    <Landmark className="w-3.5 h-3.5 text-indigo-600" /> Bank Details
                  </p>
                  {dashboard.employee.bank_details ? (
                    <>
                      <p className="text-slate-600">{dashboard.employee.bank_details.bank_name}</p>
                      <p className="font-mono text-slate-800 font-semibold">
                        {dashboard.employee.bank_details.account_number_masked}
                      </p>
                      <p className="text-slate-500">
                        IFSC: {dashboard.employee.bank_details.ifsc_code}
                      </p>
                    </>
                  ) : (
                    <p className="text-slate-500">Bank details not submitted yet.</p>
                  )}
                </div>
              </div>
              <div className="pt-2 border-t border-slate-100 flex flex-wrap gap-2">
                <button
                  type="button"
                  onClick={() => setActiveTab('tasks')}
                  className="px-3 py-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-medium"
                >
                  Go to Checklist
                </button>
                <button
                  type="button"
                  onClick={() => setActiveTab('documents')}
                  className="px-3 py-1.5 rounded-lg border border-slate-300 text-xs font-medium hover:bg-slate-50"
                >
                  Upload Documents
                </button>
                <button
                  type="button"
                  onClick={() => setActiveTab('policies')}
                  className="px-3 py-1.5 rounded-lg border border-slate-300 text-xs font-medium hover:bg-slate-50"
                >
                  Acknowledge Policies
                </button>
              </div>
            </div>

            <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-sm">
              <div className="flex items-center justify-between mb-3">
                <h3 className="text-sm font-semibold text-slate-900">Recent Notifications</h3>
                {notifications.some((n) => !n.is_read) && (
                  <button
                    type="button"
                    onClick={handleMarkAllNotificationsRead}
                    className="text-xs font-medium text-indigo-600 hover:text-indigo-700"
                  >
                    Mark all read
                  </button>
                )}
              </div>
              {notifications.length === 0 ? (
                <p className="text-xs text-slate-500">No notifications yet.</p>
              ) : (
                <div className="space-y-2.5 max-h-80 overflow-y-auto">
                  {notifications.slice(0, 8).map((n) => (
                    <div
                      key={n.id}
                      className={`p-3 rounded-lg border text-xs flex items-start justify-between gap-3 ${
                        n.is_read ? 'border-slate-200 bg-white' : 'border-indigo-200 bg-indigo-50/40'
                      }`}
                    >
                      <div>
                        <p className="font-semibold text-slate-900">{n.title}</p>
                        <p className="text-slate-600 mt-0.5">{n.message}</p>
                      </div>
                      {!n.is_read && (
                        <button
                          type="button"
                          onClick={() => handleMarkNotificationRead(n.id)}
                          className="text-[11px] font-medium text-indigo-600 hover:text-indigo-700 shrink-0"
                        >
                          Mark read
                        </button>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        </div>
      ) : activeTab === 'profile' && dashboard ? (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
          <PersonalInfoFormPanel
            employee={dashboard.employee}
            task={personalTask}
            onSaved={loadData}
            onError={setError}
            onFeedback={setFeedback}
          />
          <BankDetailsFormPanel
            employee={dashboard.employee}
            task={bankTask}
            bankDocuments={bankDocs}
            onSaved={loadData}
            onError={setError}
            onFeedback={setFeedback}
          />
        </div>
      ) : activeTab === 'tasks' ? (
        <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-sm">
          <h2 className="text-sm font-semibold text-slate-900 mb-4">
            Onboarding Checklist ({tasks.length})
          </h2>
          {tasks.length === 0 ? (
            <p className="text-xs text-slate-500">No onboarding tasks assigned yet.</p>
          ) : (
            <div className="space-y-4">
              {tasks.map((task) => {
                const isDedicatedWorkflow = [
                  'personal_info',
                  'bank_details',
                  'document',
                  'policy_ack',
                ].includes(task.task_type);
                const matchingDocs = task.doc_type
                  ? documents.filter(
                      (d) =>
                        String(d.doc_type || '').toLowerCase() ===
                        String(task.doc_type || '').toLowerCase()
                    )
                  : [];

                return (
                  <div
                    key={task.id}
                    className="p-4 rounded-xl border border-slate-200 space-y-3"
                  >
                    <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-3">
                      <div className="space-y-1">
                        <div className="flex flex-wrap items-center gap-2">
                          <p className="text-sm font-semibold text-slate-900">{task.title}</p>
                          <span
                            className={`px-2 py-0.5 rounded-full text-[11px] font-medium border ${
                              task.assigned_by_role === 'MANAGER'
                                ? 'bg-indigo-50 text-indigo-700 border-indigo-200'
                                : task.assigned_by_role === 'HR' || task.assigned_by_role === 'ADMIN'
                                  ? 'bg-purple-50 text-purple-700 border-purple-200'
                                  : 'bg-slate-50 text-slate-600 border-slate-200'
                            }`}
                          >
                            {task.assigned_by_role === 'MANAGER'
                              ? `Manager Assigned${task.assigned_by_name ? ` · ${task.assigned_by_name}` : ''}`
                              : task.assigned_by_role === 'HR' || task.assigned_by_role === 'ADMIN'
                                ? `${task.assigned_by_role} Assigned`
                                : 'Standard Onboarding'}
                          </span>
                          <StatusBadge value={task.priority} />
                          <StatusBadge value={task.status} />
                          {task.is_overdue && (
                            <span className="px-2 py-0.5 rounded-full bg-rose-50 text-rose-700 border border-rose-200 text-[11px] font-semibold">
                              Overdue
                            </span>
                          )}
                          {task.requires_hr_verification && (
                            <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-slate-100 text-slate-700 text-[11px] font-medium">
                              <ShieldAlert className="w-3 h-3" /> HR Verification Required
                            </span>
                          )}
                        </div>
                        {task.description && (
                          <p className="text-xs text-slate-600">{task.description}</p>
                        )}
                        {task.doc_type === 'Educational Certificates' && matchingDocs.length > 0 && (
                          <p className="text-[11px] text-indigo-700 font-medium">
                            {matchingDocs.length} certificate(s) uploaded ·{' '}
                            {matchingDocs.filter((d) => d.status === 'approved').length} approved ·{' '}
                            {matchingDocs.filter((d) => d.status === 'pending').length} pending review
                          </p>
                        )}
                        {task.task_type === 'policy_ack' && (
                          <p className="text-[11px] text-indigo-700 font-medium">
                            Acknowledged {policySummary.acknowledged} of {policySummary.total} published policies
                          </p>
                        )}
                        {task.rejection_reason && (
                          <p className="text-xs font-medium text-rose-700">
                            Rejection Reason: {task.rejection_reason}
                          </p>
                        )}
                        <p className="text-[11px] text-slate-400">
                          {task.category} · Due {task.due_date}
                        </p>
                      </div>

                      <div className="flex flex-wrap items-center gap-2 shrink-0">
                        {isDedicatedWorkflow ? (
                          <button
                            type="button"
                            onClick={() => openWorkflowForTask(task)}
                            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-medium"
                          >
                            {task.task_type === 'personal_info'
                              ? 'Open Personal Info Form'
                              : task.task_type === 'bank_details'
                                ? 'Open Bank Details Form'
                                : task.task_type === 'policy_ack'
                                  ? 'Read & Acknowledge Policies'
                                  : task.status === 'rejected'
                                    ? 'Re-upload Document'
                                    : task.doc_type === 'Educational Certificates'
                                      ? 'Upload Certificates'
                                      : 'Upload Document'}
                          </button>
                        ) : (
                          <select
                            value={task.status}
                            onChange={(e) => handleTaskStatusChange(task.id, e.target.value)}
                            className="px-3 py-1.5 rounded-lg border border-slate-300 text-xs font-medium bg-white"
                          >
                            <option value="pending">Pending</option>
                            <option value="in_progress">In Progress</option>
                            <option value="submitted">Submitted</option>
                            <option value="completed">Completed</option>
                          </select>
                        )}
                      </div>
                    </div>

                    <div className="pt-2 border-t border-slate-100 flex flex-wrap items-center gap-2">
                      <input
                        type="text"
                        placeholder="Optional submission note for HR..."
                        value={taskNotes[task.id] ?? ''}
                        onChange={(e) => setTaskNotes({ ...taskNotes, [task.id]: e.target.value })}
                        className="flex-1 min-w-[220px] px-3 py-1.5 rounded-lg border border-slate-300 text-xs"
                      />
                      <button
                        type="button"
                        disabled={savingNoteId === task.id}
                        onClick={() => handleSaveTaskNote(task.id)}
                        className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 text-xs font-medium text-slate-700"
                      >
                        <Save className="w-3.5 h-3.5" />
                        {savingNoteId === task.id ? 'Saving...' : 'Save Note'}
                      </button>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      ) : activeTab === 'documents' ? (
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
          <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-sm h-fit">
            <div className="flex items-center justify-between mb-4">
              <h2 className="text-sm font-semibold text-slate-900">
                {replaceDocId ? 'Re-upload Rejected Document' : 'Upload Document'}
              </h2>
              {replaceDocId && (
                <button
                  type="button"
                  onClick={() => {
                    setReplaceDocId(null);
                    setDocTitle('');
                    setDocSubmissionNote('');
                  }}
                  className="text-xs text-slate-500 hover:text-slate-700"
                >
                  Cancel
                </button>
              )}
            </div>
            <form onSubmit={handleUploadDocument} className="space-y-3">
              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1">
                  Document Type
                </label>
                <select
                  value={docType}
                  disabled={Boolean(replaceDocId)}
                  onChange={(e) => {
                    setDocType(e.target.value);
                    setDocFiles([]);
                  }}
                  className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm bg-white disabled:bg-slate-50"
                >
                  <option value="Identity Proof">Identity Proof</option>
                  <option value="Address Proof">Address Proof</option>
                  <option value="Educational Certificates">
                    Educational Certificates (Multiple Allowed)
                  </option>
                  <option value="Bank Details">Bank Details (Cancelled Cheque / Passbook)</option>
                  <option value="Tax Form">Tax Form</option>
                  <option value="Signed Offer Letter">Signed Offer Letter</option>
                </select>
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1">
                  Document Title {docType === 'Educational Certificates' ? '(or auto-named per file)' : '*'}
                </label>
                <input
                  type="text"
                  required={docType !== 'Educational Certificates' || docFiles.length <= 1}
                  placeholder={
                    docType === 'Educational Certificates'
                      ? 'e.g. B.Tech Degree / Semester Marksheet'
                      : 'e.g. Passport Copy'
                  }
                  value={docTitle}
                  onChange={(e) => setDocTitle(e.target.value)}
                  className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1">
                  {docType === 'Educational Certificates' && !replaceDocId
                    ? 'Select File(s) — Multiple PDF/Image files supported (max 5 MB each)'
                    : 'File (PDF, PNG, JPG, TXT, DOCX · max 5 MB)'}
                </label>
                <input
                  type="file"
                  required
                  multiple={docType === 'Educational Certificates' && !replaceDocId}
                  accept=".pdf,.png,.jpg,.jpeg,.txt,.docx"
                  onChange={(e) => setDocFiles(Array.from(e.target.files || []))}
                  className="w-full text-xs text-slate-600"
                />
                {docFiles.length > 1 && (
                  <p className="text-[11px] text-indigo-700 mt-1">
                    {docFiles.length} files queued for individual HR verification.
                  </p>
                )}
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1">
                  Submission Note (Optional)
                </label>
                <input
                  type="text"
                  placeholder="Optional note for HR reviewer"
                  value={docSubmissionNote}
                  onChange={(e) => setDocSubmissionNote(e.target.value)}
                  className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
                />
              </div>
              <button
                type="submit"
                disabled={uploading}
                className="w-full py-2.5 rounded-lg bg-indigo-600 hover:bg-indigo-700 disabled:opacity-60 text-white text-sm font-semibold"
              >
                {uploading
                  ? 'Uploading...'
                  : replaceDocId
                    ? 'Re-upload Document'
                    : docFiles.length > 1
                      ? `Upload ${docFiles.length} Documents`
                      : 'Submit Document'}
              </button>
            </form>
          </div>

          <div className="lg:col-span-2 bg-white rounded-xl border border-slate-200 p-5 shadow-sm">
            <h2 className="text-sm font-semibold text-slate-900 mb-4">
              Verification Status ({documents.length})
            </h2>
            {documents.length === 0 ? (
              <p className="text-xs text-slate-500">You have not uploaded any documents yet.</p>
            ) : (
              <div className="space-y-3">
                {documents.map((doc) => (
                  <div
                    key={doc.id}
                    className="p-4 rounded-lg border border-slate-200 flex flex-wrap items-center justify-between gap-3"
                  >
                    <div>
                      <div className="flex items-center gap-2">
                        <p className="text-sm font-semibold text-slate-900">{doc.title}</p>
                        <StatusBadge value={doc.status} />
                      </div>
                      <p className="text-xs text-slate-500 mt-1">
                        {doc.doc_type} · {doc.file_name}
                      </p>
                      {doc.submission_notes && (
                        <p className="text-xs text-slate-600 mt-1">
                          Your Note: {doc.submission_notes}
                        </p>
                      )}
                      {(doc.rejection_reason || doc.review_notes) && (
                        <p className="text-xs text-rose-700 mt-1">
                          HR Feedback: {doc.rejection_reason || doc.review_notes}
                        </p>
                      )}
                    </div>
                    <div className="flex items-center gap-2">
                      {doc.status === 'rejected' && (
                        <button
                          type="button"
                          onClick={() => startReupload(doc)}
                          className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-amber-600 hover:bg-amber-700 text-white text-xs font-medium"
                        >
                          <RefreshCw className="w-3.5 h-3.5" /> Re-upload
                        </button>
                      )}
                      <button
                        type="button"
                        onClick={() => handleDownloadOwnDoc(doc)}
                        className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg border border-slate-300 text-xs font-medium hover:bg-slate-50"
                      >
                        <Download className="w-3.5 h-3.5" /> Download
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      ) : activeTab === 'policies' ? (
        <div className="space-y-4">
          <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-sm flex flex-wrap items-center justify-between gap-4">
            <div>
              <h2 className="text-sm font-semibold text-slate-900">
                Company Onboarding Policies &amp; Acknowledgement
              </h2>
              <p className="text-xs text-slate-500 mt-0.5">
                Read each published policy carefully and submit your explicit acknowledgement.
              </p>
            </div>
            <div className="flex items-center gap-2 text-xs">
              <span className="font-semibold text-indigo-700">
                {policySummary.acknowledged}/{policySummary.total} Acknowledged
              </span>
              <StatusBadge value={policySummary.all_acknowledged ? 'completed' : 'pending'} />
            </div>
          </div>

          {policies.length === 0 ? (
            <div className="bg-white rounded-xl border border-slate-200 p-5 text-xs text-slate-500">
              No published company policies are available yet.
            </div>
          ) : (
            <div className="space-y-4">
              {policies.map((p) => (
                <div key={p.id} className="bg-white rounded-xl border border-slate-200 p-5 shadow-sm space-y-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-2">
                      <h3 className="text-sm font-semibold text-slate-900">{p.title}</h3>
                      <span className="text-[11px] font-medium px-2 py-0.5 rounded bg-indigo-50 text-indigo-700">
                        {p.category}
                      </span>
                      <span className="text-[11px] font-mono px-2 py-0.5 rounded bg-slate-100 text-slate-700">
                        v{p.version || 1}
                      </span>
                    </div>
                    {p.acknowledged ? (
                      <StatusBadge value="approved" />
                    ) : (
                      <StatusBadge value="pending" />
                    )}
                  </div>

                  <p className="text-xs text-slate-600 leading-relaxed whitespace-pre-line">
                    {p.content}
                  </p>

                  {p.acknowledged ? (
                    <div className="rounded-lg bg-emerald-50 border border-emerald-200 px-3 py-2 text-xs text-emerald-800 flex flex-wrap items-center justify-between gap-2">
                      <span>
                        Acknowledged on{' '}
                        {p.acknowledged_at
                          ? new Date(p.acknowledged_at).toLocaleString()
                          : 'recorded'}{' '}
                        (v{p.version || 1})
                      </span>
                      {p.acknowledgement_notes && (
                        <span className="text-emerald-700">Note: {p.acknowledgement_notes}</span>
                      )}
                    </div>
                  ) : (
                    <div className="pt-3 border-t border-slate-100 space-y-2.5 text-xs">
                      <label className="flex items-center gap-2 text-slate-800 font-medium cursor-pointer">
                        <input
                          type="checkbox"
                          checked={Boolean(policyChecked[p.id])}
                          onChange={(e) =>
                            setPolicyChecked({ ...policyChecked, [p.id]: e.target.checked })
                          }
                          className="rounded border-slate-300 text-indigo-600"
                        />
                        <span>
                          I have read and acknowledge {p.title} (Version {p.version || 1})
                        </span>
                      </label>
                      <div className="flex flex-wrap items-center gap-2">
                        <input
                          type="text"
                          placeholder="Optional acknowledgement note..."
                          value={policyNotes[p.id] || ''}
                          onChange={(e) =>
                            setPolicyNotes({ ...policyNotes, [p.id]: e.target.value })
                          }
                          className="flex-1 min-w-[220px] px-3 py-1.5 rounded-lg border border-slate-300 text-xs"
                        />
                        <button
                          type="button"
                          disabled={acknowledgingId === p.id || !policyChecked[p.id]}
                          onClick={() => handleAcknowledgePolicy(p)}
                          className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-700 disabled:opacity-50 text-white text-xs font-semibold"
                        >
                          <CheckCircle2 className="w-3.5 h-3.5" />
                          {acknowledgingId === p.id ? 'Recording...' : 'Confirm & Acknowledge'}
                        </button>
                      </div>
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      ) : (
        <AIAssistantPanel />
      )}
    </Layout>
  );
}
