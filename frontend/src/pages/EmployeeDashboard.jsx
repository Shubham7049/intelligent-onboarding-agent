import { useCallback, useEffect, useState } from 'react';
import {
  Bell,
  BookOpen,
  Bot,
  CheckCircle2,
  ClipboardList,
  Download,
  FileUp,
  LayoutDashboard,
  RefreshCw,
  ShieldAlert,
} from 'lucide-react';
import apiClient, { extractErrorMessage } from '../api/client';
import AIAssistantPanel from '../components/AIAssistantPanel';
import Layout from '../components/Layout';
import LoadingState from '../components/LoadingState';
import StatCard from '../components/StatCard';
import StatusBadge from '../components/StatusBadge';

const NAV_ITEMS = [
  { id: 'overview', label: 'My Onboarding', icon: LayoutDashboard },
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
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [feedback, setFeedback] = useState('');

  // Personal info edit form
  const [personalForm, setPersonalForm] = useState({
    phone: '',
    location: '',
    address: '',
    emergency_contact: '',
    bank_name: '',
    bank_account_last4: '',
  });
  const [savingPersonal, setSavingPersonal] = useState(false);

  // Task submission notes
  const [taskNotes, setTaskNotes] = useState({});

  // Document upload / re-upload state
  const [docTitle, setDocTitle] = useState('');
  const [docType, setDocType] = useState('Identity Proof');
  const [replaceDocId, setReplaceDocId] = useState(null);
  const [docFile, setDocFile] = useState(null);
  const [uploading, setUploading] = useState(false);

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
      const empData = dashRes.data.employee;
      setDashboard(dashRes.data);
      setPersonalForm({
        phone: empData.phone || '',
        location: empData.location || '',
        address: empData.address || '',
        emergency_contact: empData.emergency_contact || '',
        bank_name: empData.bank_name || '',
        bank_account_last4: empData.bank_account_last4 || '',
      });
      setTasks(taskRes.data.tasks || []);
      setDocuments(docRes.data.documents || []);
      setNotifications(notifRes.data.notifications || []);
      setPolicies(polRes.data.policies || []);
    } catch (err) {
      setError(extractErrorMessage(err, 'Failed to load onboarding workspace.'));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadData();
  }, [loadData]);

  const handleSavePersonalInfo = async (e) => {
    e.preventDefault();
    setSavingPersonal(true);
    setError('');
    setFeedback('');
    try {
      await apiClient.put('/employees/me/personal-info', personalForm);
      setFeedback('Personal and payroll information saved.');
      await loadData();
    } catch (err) {
      setError(extractErrorMessage(err, 'Failed to save personal information.'));
    } finally {
      setSavingPersonal(false);
    }
  };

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

  const handleUploadDocument = async (e) => {
    e.preventDefault();
    if (!docFile) return;
    setUploading(true);
    setError('');
    setFeedback('');
    try {
      const formData = new FormData();
      formData.append('title', docTitle);
      formData.append('doc_type', docType);
      if (replaceDocId) {
        formData.append('replace_document_id', replaceDocId);
      }
      formData.append('file', docFile);
      await apiClient.post('/documents/upload', formData);
      setFeedback(
        replaceDocId
          ? `Re-uploaded "${docTitle}" for HR verification.`
          : `Uploaded "${docTitle}" for HR verification.`
      );
      setDocTitle('');
      setReplaceDocId(null);
      setDocFile(null);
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
    setActiveTab('documents');
  };

  const jumpToUploadForTask = (task) => {
    setReplaceDocId(null);
    setDocTitle(task.doc_type || task.title);
    setDocType(task.doc_type || 'Identity Proof');
    setActiveTab('documents');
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

  return (
    <Layout
      title="Employee Onboarding Portal"
      subtitle="Complete your checklist, upload verification documents, and track HR approvals"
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

          <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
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
              title="Unread Notifications"
              value={notifications.filter((n) => !n.is_read).length}
              subtitle={`${notifications.length} total notifications`}
              icon={Bell}
              accent="amber"
            />
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
            <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-sm">
              <h3 className="text-sm font-semibold text-slate-900 mb-3">
                Personal &amp; Bank Information
              </h3>
              <form onSubmit={handleSavePersonalInfo} className="space-y-3 text-xs">
                <div className="grid grid-cols-2 gap-3">
                  <div>
                    <label className="block font-medium text-slate-600 mb-1">Phone</label>
                    <input
                      type="text"
                      value={personalForm.phone}
                      onChange={(e) => setPersonalForm({ ...personalForm, phone: e.target.value })}
                      className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
                    />
                  </div>
                  <div>
                    <label className="block font-medium text-slate-600 mb-1">Location</label>
                    <input
                      type="text"
                      value={personalForm.location}
                      onChange={(e) => setPersonalForm({ ...personalForm, location: e.target.value })}
                      className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
                    />
                  </div>
                </div>
                <div>
                  <label className="block font-medium text-slate-600 mb-1">Residential Address</label>
                  <input
                    type="text"
                    placeholder="Street, City, Postal Code"
                    value={personalForm.address}
                    onChange={(e) => setPersonalForm({ ...personalForm, address: e.target.value })}
                    className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
                  />
                </div>
                <div>
                  <label className="block font-medium text-slate-600 mb-1">Emergency Contact</label>
                  <input
                    type="text"
                    placeholder="Name & Phone Number"
                    value={personalForm.emergency_contact}
                    onChange={(e) =>
                      setPersonalForm({ ...personalForm, emergency_contact: e.target.value })
                    }
                    className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
                  />
                </div>
                <div className="grid grid-cols-2 gap-3">
                  <div>
                    <label className="block font-medium text-slate-600 mb-1">Bank Name</label>
                    <input
                      type="text"
                      placeholder="e.g. HDFC / Chase"
                      value={personalForm.bank_name}
                      onChange={(e) => setPersonalForm({ ...personalForm, bank_name: e.target.value })}
                      className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
                    />
                  </div>
                  <div>
                    <label className="block font-medium text-slate-600 mb-1">
                      Account Last 4 Digits
                    </label>
                    <input
                      type="text"
                      maxLength={4}
                      placeholder="1234"
                      value={personalForm.bank_account_last4}
                      onChange={(e) =>
                        setPersonalForm({ ...personalForm, bank_account_last4: e.target.value })
                      }
                      className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
                    />
                  </div>
                </div>
                <button
                  type="submit"
                  disabled={savingPersonal}
                  className="px-4 py-2 rounded-lg bg-indigo-600 hover:bg-indigo-700 disabled:opacity-60 text-white text-xs font-semibold"
                >
                  {savingPersonal ? 'Saving...' : 'Save Personal Info'}
                </button>
              </form>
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
      ) : activeTab === 'tasks' ? (
        <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-sm">
          <h2 className="text-sm font-semibold text-slate-900 mb-4">
            Onboarding Checklist ({tasks.length})
          </h2>
          {tasks.length === 0 ? (
            <p className="text-xs text-slate-500">No onboarding tasks assigned yet.</p>
          ) : (
            <div className="space-y-3">
              {tasks.map((task) => (
                <div
                  key={task.id}
                  className="p-4 rounded-xl border border-slate-200 flex flex-col lg:flex-row lg:items-center justify-between gap-4"
                >
                  <div className="space-y-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <p className="text-sm font-semibold text-slate-900">{task.title}</p>
                      <StatusBadge value={task.priority} />
                      <StatusBadge value={task.status} />
                      {task.requires_hr_verification && (
                        <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-slate-100 text-slate-700 text-[11px] font-medium">
                          <ShieldAlert className="w-3 h-3" /> HR Verification Required
                        </span>
                      )}
                    </div>
                    {task.description && <p className="text-xs text-slate-600">{task.description}</p>}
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
                    {task.requires_hr_verification ? (
                      <button
                        type="button"
                        onClick={() => jumpToUploadForTask(task)}
                        className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-medium"
                      >
                        <FileUp className="w-3.5 h-3.5" />
                        {task.status === 'rejected' ? 'Re-upload Document' : 'Upload Document'}
                      </button>
                    ) : (
                      <>
                        <input
                          type="text"
                          placeholder="Submission note (optional)"
                          value={taskNotes[task.id] || ''}
                          onChange={(e) => setTaskNotes({ ...taskNotes, [task.id]: e.target.value })}
                          className="px-2.5 py-1.5 rounded-lg border border-slate-300 text-xs w-44"
                        />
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
                      </>
                    )}
                  </div>
                </div>
              ))}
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
                  }}
                  className="text-xs text-slate-500 hover:text-slate-700"
                >
                  Cancel
                </button>
              )}
            </div>
            <form onSubmit={handleUploadDocument} className="space-y-3">
              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1">Document Title</label>
                <input
                  type="text"
                  required
                  placeholder="e.g. Passport Copy"
                  value={docTitle}
                  onChange={(e) => setDocTitle(e.target.value)}
                  className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1">Document Type</label>
                <select
                  value={docType}
                  onChange={(e) => setDocType(e.target.value)}
                  className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm bg-white"
                >
                  <option value="Identity Proof">Identity Proof</option>
                  <option value="Address Proof">Address Proof</option>
                  <option value="Educational Certificates">Educational Certificates</option>
                  <option value="Tax Form">Tax Form</option>
                  <option value="Signed Offer Letter">Signed Offer Letter</option>
                  <option value="Bank Details">Bank Details</option>
                </select>
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1">
                  File (PDF, PNG, JPG, TXT, DOCX · max 5 MB)
                </label>
                <input
                  type="file"
                  required
                  accept=".pdf,.png,.jpg,.jpeg,.txt,.docx"
                  onChange={(e) => setDocFile(e.target.files?.[0] || null)}
                  className="w-full text-xs text-slate-600"
                />
              </div>
              <button
                type="submit"
                disabled={uploading}
                className="w-full py-2.5 rounded-lg bg-indigo-600 hover:bg-indigo-700 disabled:opacity-60 text-white text-sm font-semibold"
              >
                {uploading ? 'Uploading...' : replaceDocId ? 'Re-upload Document' : 'Submit Document'}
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
        <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-sm">
          <h2 className="text-sm font-semibold text-slate-900 mb-4">Company Onboarding Policies</h2>
          <div className="space-y-4">
            {policies.map((p) => (
              <div key={p.id} className="p-4 rounded-xl border border-slate-200">
                <div className="flex items-center justify-between gap-2">
                  <h3 className="text-sm font-semibold text-slate-900">{p.title}</h3>
                  <span className="text-[11px] font-medium px-2 py-0.5 rounded bg-indigo-50 text-indigo-700">
                    {p.category}
                  </span>
                </div>
                <p className="mt-2 text-xs text-slate-600 leading-relaxed whitespace-pre-line">
                  {p.content}
                </p>
              </div>
            ))}
          </div>
        </div>
      ) : (
        <AIAssistantPanel />
      )}
    </Layout>
  );
}
