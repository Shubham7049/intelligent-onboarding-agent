import { useCallback, useEffect, useState } from 'react';
import {
  BarChart3,
  BookOpen,
  Bot,
  CheckCircle2,
  ClipboardList,
  FileCheck2,
  Trash2,
  Upload,
  Users,
} from 'lucide-react';
import apiClient, { extractBlobErrorMessage, extractErrorMessage } from '../api/client';
import AIAssistantPanel from '../components/AIAssistantPanel';
import ConfirmDialog from '../components/ConfirmDialog';
import EmployeeManagementPanel from '../components/EmployeeManagementPanel';
import Layout from '../components/Layout';
import LoadingState from '../components/LoadingState';
import StatCard from '../components/StatCard';
import StatusBadge from '../components/StatusBadge';
import SubmittedDocumentCard, {
  applyDocumentVerificationUpdate,
} from '../components/SubmittedDocumentCard';

const NAV_ITEMS = [
  { id: 'analytics', label: 'Onboarding Analytics', icon: BarChart3 },
  { id: 'employees', label: 'Employee Management', icon: Users },
  { id: 'tasks', label: 'Onboarding Tasks', icon: ClipboardList },
  { id: 'documents', label: 'Document Review', icon: FileCheck2 },
  { id: 'policies', label: 'Policies & RAG', icon: BookOpen },
  { id: 'assistant', label: 'AI Assistant', icon: Bot },
];

export default function HRDashboard() {
  const [activeTab, setActiveTab] = useState('analytics');
  const [analytics, setAnalytics] = useState(null);
  const [employees, setEmployees] = useState([]);
  const [tasks, setTasks] = useState([]);
  const [documents, setDocuments] = useState([]);
  const [taskStatusFilter, setTaskStatusFilter] = useState('incomplete');
  const [docStatusFilter, setDocStatusFilter] = useState('pending');
  const [policies, setPolicies] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [feedback, setFeedback] = useState('');

  const [taskForm, setTaskForm] = useState({
    employee_id: '',
    title: '',
    description: '',
    category: 'Compliance',
    priority: 'medium',
    due_date: '2026-12-30',
  });

  const [policyForm, setPolicyForm] = useState({
    title: '',
    category: 'General',
    content: '',
    is_published: true,
  });

  const [pdfTitle, setPdfTitle] = useState('');
  const [pdfCategory, setPdfCategory] = useState('General');
  const [pdfPublished, setPdfPublished] = useState(true);
  const [pdfFile, setPdfFile] = useState(null);
  const [uploadingPdf, setUploadingPdf] = useState(false);
  const [reviewNotes, setReviewNotes] = useState({});
  const [verifyingDocId, setVerifyingDocId] = useState(null);
  const [confirmAction, setConfirmAction] = useState(null);

  const loadAll = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const [anRes, empRes, taskRes, docRes, polRes] = await Promise.all([
        apiClient.get('/hr/analytics'),
        apiClient.get('/employees'),
        apiClient.get('/hr/tasks'),
        apiClient.get('/documents', { params: docStatusFilter ? { status: docStatusFilter } : {} }),
        apiClient.get('/hr/policies'),
      ]);
      setAnalytics(anRes.data);
      const empList = empRes.data.employees || [];
      setEmployees(empList);
      setTasks(taskRes.data.tasks || []);
      setDocuments(docRes.data.documents || []);
      setPolicies(polRes.data.policies || []);
      setTaskForm((prev) => {
        if (empList.length === 0) return { ...prev, employee_id: '' };
        const stillExists = empList.some((e) => e.id === prev.employee_id);
        return stillExists ? prev : { ...prev, employee_id: empList[0].id };
      });
    } catch (err) {
      setError(extractErrorMessage(err, 'Failed to load HR dashboard data.'));
    } finally {
      setLoading(false);
    }
  }, [docStatusFilter]);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  const handleAssignTask = async (e) => {
    e.preventDefault();
    setError('');
    setFeedback('');
    try {
      await apiClient.post(`/onboarding/${taskForm.employee_id}/tasks`, taskForm);
      setFeedback(`Assigned task "${taskForm.title}".`);
      setTaskForm((prev) => ({ ...prev, title: '', description: '' }));
      await loadAll();
    } catch (err) {
      setError(extractErrorMessage(err, 'Failed to assign onboarding task.'));
    }
  };

  const handleUpdateTaskStatus = async (taskId, newStatus) => {
    setError('');
    setFeedback('');
    try {
      await apiClient.put(`/onboarding/tasks/${taskId}`, { status: newStatus });
      setFeedback(`Task status updated to "${newStatus.replace('_', ' ')}".`);
      await loadAll();
    } catch (err) {
      setError(extractErrorMessage(err, 'Failed to update task status.'));
    }
  };

  const handleVerifyDoc = async (docId, status) => {
    if (verifyingDocId === docId) return;
    const note = (reviewNotes[docId] || '').trim();
    if (status === 'rejected' && !note) {
      setError('Please enter a rejection reason before rejecting a document.');
      return;
    }
    setVerifyingDocId(docId);
    setError('');
    setFeedback('');
    try {
      const { data } = await apiClient.put(`/documents/${docId}/verify`, {
        status,
        reason: note,
        review_notes: note,
      });
      const updatedDoc = data?.document;
      if (updatedDoc) {
        setDocuments((prev) => applyDocumentVerificationUpdate(prev, updatedDoc, docStatusFilter));
      }
      setReviewNotes((prev) => {
        const next = { ...prev };
        delete next[docId];
        return next;
      });
      setFeedback(`Document ${status}. Employee checklist and progress updated.`);
      await loadAll();
    } catch (err) {
      setError(extractErrorMessage(err, 'Failed to verify document.'));
      if (err?.response?.status === 409) {
        await loadAll();
      }
    } finally {
      setVerifyingDocId(null);
    }
  };

  const handleDownloadDoc = async (doc) => {
    setError('');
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
      setError(await extractBlobErrorMessage(err, 'Could not download document.'));
    }
  };

  const handleCreatePolicy = async (e) => {
    e.preventDefault();
    setError('');
    setFeedback('');
    try {
      const { data } = await apiClient.post('/hr/policies', policyForm);
      setFeedback(
        policyForm.is_published
          ? `Policy published (${data.chunks_indexed} vector chunks indexed in ChromaDB).`
          : 'Policy saved as unpublished draft.'
      );
      setPolicyForm({ title: '', category: 'General', content: '', is_published: true });
      await loadAll();
    } catch (err) {
      setError(extractErrorMessage(err, 'Failed to create policy.'));
    }
  };

  const handleUploadPolicyPdf = async (e) => {
    e.preventDefault();
    if (!pdfFile || uploadingPdf) return;
    setUploadingPdf(true);
    setError('');
    setFeedback('');
    try {
      const formData = new FormData();
      formData.append('title', pdfTitle);
      formData.append('category', pdfCategory);
      formData.append('is_published', String(pdfPublished));
      formData.append('file', pdfFile);
      const { data } = await apiClient.post('/hr/policies/upload-pdf', formData);
      setFeedback(
        pdfPublished
          ? `PDF extracted via PyMuPDF and indexed (${data.chunks_indexed} chunks).`
          : 'Policy PDF saved as unpublished draft.'
      );
      setPdfTitle('');
      setPdfFile(null);
      await loadAll();
    } catch (err) {
      setError(extractErrorMessage(err, 'Failed to upload policy PDF.'));
    } finally {
      setUploadingPdf(false);
    }
  };

  const handleTogglePolicyPublish = async (policy) => {
    setError('');
    setFeedback('');
    const nextState = policy.is_published === false;
    try {
      await apiClient.patch(`/hr/policies/${policy.id}/publish`, null, {
        params: { is_published: nextState },
      });
      setFeedback(nextState ? `Published "${policy.title}".` : `Unpublished "${policy.title}".`);
      await loadAll();
    } catch (err) {
      setError(extractErrorMessage(err, 'Failed to update policy publish status.'));
    }
  };

  const handleDeletePolicy = async (policy) => {
    setError('');
    setFeedback('');
    try {
      await apiClient.delete(`/hr/policies/${policy.id}`);
      setFeedback(`Deleted policy "${policy.title}" and removed its vector chunks.`);
      await loadAll();
    } catch (err) {
      setError(extractErrorMessage(err, 'Failed to delete policy.'));
    }
  };

  return (
    <Layout
      title="HR Onboarding Operations"
      subtitle="Manage your assigned hires, onboarding checklists, document verifications, and policies"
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

      {loading && !analytics ? (
        <LoadingState message="Loading HR workspace..." />
      ) : activeTab === 'analytics' && analytics ? (
        <div className="space-y-6">
          {analytics.summary.total_employees === 0 && (
            <div className="rounded-xl border border-indigo-200 bg-indigo-50/50 px-5 py-4 text-xs text-indigo-900 flex flex-wrap items-center justify-between gap-3">
              <div>
                <p className="font-semibold text-sm text-indigo-950">
                  No Employees Assigned Yet
                </p>
                <p className="text-indigo-800 mt-0.5">
                  Your HR workspace only shows employees assigned to you. Create a new employee or ask an Administrator to assign employees to your queue.
                </p>
              </div>
              <button
                type="button"
                onClick={() => setActiveTab('employees')}
                className="px-3.5 py-2 rounded-lg bg-indigo-600 hover:bg-indigo-700 text-white font-semibold text-xs"
              >
                Add Assigned Employee
              </button>
            </div>
          )}

          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
            <StatCard
              title="Assigned Employees"
              value={analytics.summary.total_employees}
              subtitle={`${analytics.employee_status.in_progress || 0} in progress · ${analytics.employee_status.completed || 0} completed · ${analytics.employee_status.not_started || 0} pending`}
              icon={Users}
              accent="indigo"
            />
            <StatCard
              title="Avg Completion"
              value={`${analytics.summary.average_progress}%`}
              subtitle={`${analytics.summary.total_tasks - (analytics.task_status.completed || 0)} incomplete tasks`}
              icon={BarChart3}
              accent="emerald"
            />
            <StatCard
              title="Pending Documents"
              value={analytics.document_status.pending || 0}
              subtitle={`${analytics.document_status.approved || 0} approved · ${analytics.document_status.rejected || 0} rejected`}
              icon={FileCheck2}
              accent="amber"
            />
            <StatCard
              title="New Joiners"
              value={analytics.summary.new_joiners_count || 0}
              subtitle={`${analytics.summary.total_policies} published policies`}
              icon={BookOpen}
              accent="slate"
            />
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
            <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-sm">
              <h2 className="text-sm font-semibold text-slate-900 mb-4">
                Department Onboarding Progress
              </h2>
              {analytics.departments.length === 0 ? (
                <p className="text-xs text-slate-500">
                  No assigned employees in any department yet.
                </p>
              ) : (
                <div className="space-y-3.5">
                  {analytics.departments.map((d) => (
                    <div key={d.department}>
                      <div className="flex justify-between text-xs mb-1">
                        <span className="font-medium text-slate-800">
                          {d.department} ({d.employee_count} hires)
                        </span>
                        <span className="font-semibold text-indigo-600">{d.avg_progress}%</span>
                      </div>
                      <div className="h-2.5 rounded-full bg-slate-100 overflow-hidden">
                        <div
                          className="h-full bg-indigo-600 rounded-full"
                          style={{ width: `${d.avg_progress}%` }}
                        />
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>

            <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-sm">
              <h2 className="text-sm font-semibold text-slate-900 mb-4">Task &amp; Document Breakdown</h2>
              <div className="grid grid-cols-2 gap-4 text-xs">
                <div className="p-3.5 rounded-lg bg-slate-50 border border-slate-100 space-y-2">
                  <p className="font-semibold text-slate-700">Onboarding Tasks</p>
                  <div className="flex justify-between">
                    <span>Pending</span>
                    <span className="font-bold">{analytics.task_status.pending || 0}</span>
                  </div>
                  <div className="flex justify-between">
                    <span>In Progress</span>
                    <span className="font-bold">{analytics.task_status.in_progress || 0}</span>
                  </div>
                  <div className="flex justify-between">
                    <span>Submitted</span>
                    <span className="font-bold text-indigo-600">{analytics.task_status.submitted || 0}</span>
                  </div>
                  <div className="flex justify-between">
                    <span>Completed</span>
                    <span className="font-bold text-emerald-600">{analytics.task_status.completed || 0}</span>
                  </div>
                  <div className="flex justify-between">
                    <span>Rejected</span>
                    <span className="font-bold text-rose-600">{analytics.task_status.rejected || 0}</span>
                  </div>
                </div>
                <div className="p-3.5 rounded-lg bg-slate-50 border border-slate-100 space-y-2">
                  <p className="font-semibold text-slate-700">Documents</p>
                  <div className="flex justify-between">
                    <span>Pending Review</span>
                    <span className="font-bold text-amber-600">{analytics.document_status.pending || 0}</span>
                  </div>
                  <div className="flex justify-between">
                    <span>Approved</span>
                    <span className="font-bold text-emerald-600">{analytics.document_status.approved || 0}</span>
                  </div>
                  <div className="flex justify-between">
                    <span>Rejected</span>
                    <span className="font-bold text-rose-600">{analytics.document_status.rejected || 0}</span>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </div>
      ) : activeTab === 'employees' ? (
        <EmployeeManagementPanel
          onDataChanged={loadAll}
          onError={setError}
          onFeedback={setFeedback}
        />
      ) : activeTab === 'tasks' ? (
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
          <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-sm h-fit">
            <h2 className="text-sm font-semibold text-slate-900 mb-4">Assign Custom Onboarding Task</h2>
            <form onSubmit={handleAssignTask} className="space-y-3">
              <select
                required
                value={taskForm.employee_id}
                onChange={(e) => setTaskForm({ ...taskForm, employee_id: e.target.value })}
                className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm bg-white"
              >
                <option value="">Select Employee</option>
                {employees.map((emp) => (
                  <option key={emp.id} value={emp.id}>
                    {emp.full_name} — {emp.department}
                  </option>
                ))}
              </select>
              <input
                type="text"
                required
                placeholder="Task Title"
                value={taskForm.title}
                onChange={(e) => setTaskForm({ ...taskForm, title: e.target.value })}
                className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
              />
              <textarea
                rows={3}
                placeholder="Instructions / Description"
                value={taskForm.description}
                onChange={(e) => setTaskForm({ ...taskForm, description: e.target.value })}
                className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
              />
              <div className="grid grid-cols-2 gap-2">
                <input
                  type="text"
                  placeholder="Category"
                  value={taskForm.category}
                  onChange={(e) => setTaskForm({ ...taskForm, category: e.target.value })}
                  className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
                />
                <select
                  value={taskForm.priority}
                  onChange={(e) => setTaskForm({ ...taskForm, priority: e.target.value })}
                  className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm bg-white"
                >
                  <option value="low">Low Priority</option>
                  <option value="medium">Medium Priority</option>
                  <option value="high">High Priority</option>
                </select>
              </div>
              <input
                type="date"
                required
                value={taskForm.due_date}
                onChange={(e) => setTaskForm({ ...taskForm, due_date: e.target.value })}
                className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
              />
              <button
                type="submit"
                className="w-full py-2.5 rounded-lg bg-indigo-600 hover:bg-indigo-700 text-white text-sm font-semibold"
              >
                Assign Task
              </button>
            </form>
          </div>

          <div className="lg:col-span-2 bg-white rounded-xl border border-slate-200 p-5 shadow-sm">
            <div className="flex flex-wrap items-center justify-between gap-2 mb-4">
              <h2 className="text-sm font-semibold text-slate-900">
                Onboarding Tasks (
                {
                  tasks.filter((t) =>
                    taskStatusFilter === 'incomplete'
                      ? t.status !== 'completed'
                      : taskStatusFilter
                        ? t.status === taskStatusFilter
                        : true
                  ).length
                }
                )
              </h2>
              <select
                value={taskStatusFilter}
                onChange={(e) => setTaskStatusFilter(e.target.value)}
                className="px-3 py-1.5 rounded-lg border border-slate-300 text-xs bg-white"
              >
                <option value="incomplete">Incomplete Tasks</option>
                <option value="">All Tasks</option>
                <option value="submitted">Submitted (Awaiting Review)</option>
                <option value="pending">Pending</option>
                <option value="rejected">Rejected</option>
                <option value="completed">Completed</option>
              </select>
            </div>
            <div className="space-y-3">
              {(() => {
                const visibleTasks = tasks.filter((t) =>
                  taskStatusFilter === 'incomplete'
                    ? t.status !== 'completed'
                    : taskStatusFilter
                      ? t.status === taskStatusFilter
                      : true
                );
                if (visibleTasks.length === 0) {
                  return (
                    <p className="text-xs text-slate-500 py-4">
                      {employees.length === 0
                        ? 'No employees are currently assigned to you.'
                        : 'No onboarding tasks match the selected filter.'}
                    </p>
                  );
                }
                return visibleTasks.map((t) => (
                  <div
                    key={t.id}
                    className="p-3.5 rounded-lg border border-slate-200 flex flex-wrap items-center justify-between gap-3"
                  >
                    <div>
                      <p className="text-sm font-semibold text-slate-900">{t.title}</p>
                      <p className="text-xs text-slate-500">
                        {t.employee_name} · {t.category} · Due {t.due_date}
                      </p>
                      {t.submission_notes && (
                        <p className="text-xs text-indigo-700 mt-1">
                          Employee Note: {t.submission_notes}
                        </p>
                      )}
                    </div>
                    <div className="flex items-center gap-2">
                      <StatusBadge value={t.priority} />
                      <StatusBadge value={t.status} />
                      <select
                        value={t.status}
                        onChange={(e) => handleUpdateTaskStatus(t.id, e.target.value)}
                        className="px-2 py-1 rounded border border-slate-300 text-xs bg-white"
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
                ));
              })()}
            </div>
          </div>
        </div>
      ) : activeTab === 'documents' ? (
        <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-sm">
          <div className="flex flex-wrap items-center justify-between gap-3 mb-4">
            <h2 className="text-sm font-semibold text-slate-900">
              Submitted Employee Documents ({documents.length})
            </h2>
            <select
              value={docStatusFilter}
              onChange={(e) => setDocStatusFilter(e.target.value)}
              aria-label="Filter submitted documents by status"
              className="px-3 py-1.5 rounded-lg border border-slate-300 text-xs bg-white"
            >
              <option value="pending">Pending</option>
              <option value="approved">Approved</option>
              <option value="rejected">Rejected</option>
              <option value="reupload_requested">Re-upload Requested</option>
              <option value="">All Documents</option>
            </select>
          </div>
          {documents.length === 0 ? (
            <p className="text-xs text-slate-500">
              {employees.length === 0
                ? 'No documents yet because no employees are currently assigned to you.'
                : 'No submitted documents match the selected filter for your assigned employees.'}
            </p>
          ) : (
            <div className="space-y-4">
              {documents.map((doc) => (
                <SubmittedDocumentCard
                  key={doc.id}
                  doc={doc}
                  noteValue={reviewNotes[doc.id] || ''}
                  onNoteChange={(id, val) => setReviewNotes((prev) => ({ ...prev, [id]: val }))}
                  onDownload={handleDownloadDoc}
                  onApprove={(id) => handleVerifyDoc(id, 'approved')}
                  onReject={(targetDoc) => {
                    const note = (reviewNotes[targetDoc.id] || '').trim();
                    if (!note) {
                      setError('Please enter a rejection reason before rejecting a document.');
                      return;
                    }
                    setConfirmAction({ type: 'reject_doc', doc: targetDoc });
                  }}
                  isVerifying={verifyingDocId === doc.id}
                />
              ))}
            </div>
          )}
        </div>
      ) : activeTab === 'assistant' ? (
        <AIAssistantPanel />
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
          <div className="space-y-6">
            <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-sm">
              <h2 className="text-sm font-semibold text-slate-900 mb-3">Publish Policy (Text)</h2>
              <form onSubmit={handleCreatePolicy} className="space-y-3">
                <input
                  type="text"
                  required
                  placeholder="Policy Title"
                  value={policyForm.title}
                  onChange={(e) => setPolicyForm({ ...policyForm, title: e.target.value })}
                  className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
                />
                <input
                  type="text"
                  placeholder="Category"
                  value={policyForm.category}
                  onChange={(e) => setPolicyForm({ ...policyForm, category: e.target.value })}
                  className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
                />
                <textarea
                  rows={4}
                  required
                  placeholder="Policy content..."
                  value={policyForm.content}
                  onChange={(e) => setPolicyForm({ ...policyForm, content: e.target.value })}
                  className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
                />
                <label className="flex items-center gap-2 text-xs text-slate-700">
                  <input
                    type="checkbox"
                    checked={policyForm.is_published}
                    onChange={(e) => setPolicyForm({ ...policyForm, is_published: e.target.checked })}
                  />
                  Publish immediately to employees &amp; RAG
                </label>
                <button
                  type="submit"
                  className="w-full py-2 rounded-lg bg-indigo-600 hover:bg-indigo-700 text-white text-sm font-semibold"
                >
                  Save &amp; Index Policy
                </button>
              </form>
            </div>

            <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-sm">
              <h2 className="text-sm font-semibold text-slate-900 mb-3 flex items-center gap-2">
                <Upload className="w-4 h-4 text-indigo-600" />
                Upload Policy PDF
              </h2>
              <form onSubmit={handleUploadPolicyPdf} className="space-y-3">
                <input
                  type="text"
                  required
                  placeholder="Policy Title"
                  value={pdfTitle}
                  onChange={(e) => setPdfTitle(e.target.value)}
                  className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
                />
                <input
                  type="text"
                  placeholder="Category"
                  value={pdfCategory}
                  onChange={(e) => setPdfCategory(e.target.value)}
                  className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
                />
                <input
                  type="file"
                  accept=".pdf"
                  required
                  onChange={(e) => setPdfFile(e.target.files?.[0] || null)}
                  className="w-full text-xs text-slate-600"
                />
                <label className="flex items-center gap-2 text-xs text-slate-700">
                  <input
                    type="checkbox"
                    checked={pdfPublished}
                    onChange={(e) => setPdfPublished(e.target.checked)}
                  />
                  Publish immediately to employees &amp; RAG
                </label>
                <button
                  type="submit"
                  disabled={uploadingPdf}
                  className="w-full py-2 rounded-lg bg-slate-900 hover:bg-slate-800 disabled:opacity-60 text-white text-sm font-semibold"
                >
                  {uploadingPdf ? 'Extracting & Indexing...' : 'Extract & Index PDF'}
                </button>
              </form>
            </div>
          </div>

          <div className="lg:col-span-2 bg-white rounded-xl border border-slate-200 p-5 shadow-sm">
            <h2 className="text-sm font-semibold text-slate-900 mb-4">
              Company Policies ({policies.length})
            </h2>
            <div className="space-y-3">
              {policies.map((p) => {
                const published = p.is_published !== false;
                return (
                  <div key={p.id} className="p-4 rounded-lg border border-slate-200">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-2">
                        <p className="text-sm font-semibold text-slate-900">{p.title}</p>
                        <span
                          className={`text-[10px] font-semibold px-2 py-0.5 rounded ${
                            published
                              ? 'bg-emerald-50 text-emerald-700'
                              : 'bg-amber-50 text-amber-700'
                          }`}
                        >
                          {published ? 'Published' : 'Draft'}
                        </span>
                      </div>
                      <div className="flex items-center gap-2">
                        <span className="text-[11px] font-medium px-2 py-0.5 rounded bg-slate-100 text-slate-700">
                          {p.category}
                        </span>
                        <button
                          type="button"
                          onClick={() => handleTogglePolicyPublish(p)}
                          className="px-2 py-1 rounded border border-slate-300 text-[11px] font-medium text-slate-700 hover:bg-slate-50"
                        >
                          {published ? 'Unpublish' : 'Publish'}
                        </button>
                        <button
                          type="button"
                          onClick={() => setConfirmAction({ type: 'delete_policy', policy: p })}
                          className="inline-flex items-center gap-1 px-2 py-1 rounded border border-rose-200 text-[11px] font-medium text-rose-700 hover:bg-rose-50"
                        >
                          <Trash2 className="w-3 h-3" /> Delete
                        </button>
                      </div>
                    </div>
                    <p className="mt-2 text-xs text-slate-600 line-clamp-3">{p.content}</p>
                  </div>
                );
              })}
            </div>
          </div>
        </div>
      )}

      <ConfirmDialog
        open={Boolean(confirmAction)}
        title={
          confirmAction?.type === 'delete_policy'
            ? 'Delete Company Policy'
            : 'Reject Employee Document'
        }
        message={
          confirmAction?.type === 'delete_policy'
            ? `Delete "${confirmAction.policy?.title}"? This removes the policy and its ChromaDB vector chunks.`
            : `Reject "${confirmAction?.doc?.title}"? The employee will be notified and asked to re-upload.`
        }
        confirmLabel={confirmAction?.type === 'delete_policy' ? 'Delete Policy' : 'Reject Document'}
        tone="danger"
        onCancel={() => setConfirmAction(null)}
        onConfirm={async () => {
          const act = confirmAction;
          setConfirmAction(null);
          if (act?.type === 'delete_policy') {
            await handleDeletePolicy(act.policy);
          } else if (act?.type === 'reject_doc') {
            await handleVerifyDoc(act.doc.id, 'rejected');
          }
        }}
      />
    </Layout>
  );
}
