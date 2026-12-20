import { useCallback, useEffect, useState } from 'react';
import {
  AlertTriangle,
  BarChart3,
  Bot,
  CheckCircle2,
  ClipboardPlus,
  Clock,
  Eye,
  Users,
} from 'lucide-react';
import apiClient, { extractErrorMessage } from '../api/client';
import AIAssistantPanel from '../components/AIAssistantPanel';
import AssignTaskModal from '../components/AssignTaskModal';
import Layout from '../components/Layout';
import LoadingState from '../components/LoadingState';
import StatCard from '../components/StatCard';
import StatusBadge from '../components/StatusBadge';

const NAV_ITEMS = [
  { id: 'overview', label: 'Team Progress', icon: BarChart3 },
  { id: 'employees', label: 'Assigned Employees', icon: Users },
  { id: 'activities', label: 'Pending Activities', icon: Clock },
  { id: 'assistant', label: 'AI Assistant', icon: Bot },
];

export default function ManagerDashboard() {
  const [activeTab, setActiveTab] = useState('overview');
  const [employees, setEmployees] = useState([]);
  const [progress, setProgress] = useState(null);
  const [pending, setPending] = useState({ pending_tasks: [], pending_documents: [] });
  const [selectedDetail, setSelectedDetail] = useState(null);
  const [taskHistoryFilter, setTaskHistoryFilter] = useState('all');
  const [assignModalOpen, setAssignModalOpen] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [feedback, setFeedback] = useState('');

  const loadData = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const [empRes, progRes, actRes] = await Promise.all([
        apiClient.get('/manager/employees'),
        apiClient.get('/manager/progress'),
        apiClient.get('/manager/pending-activities'),
      ]);
      setEmployees(empRes.data.employees || []);
      setProgress(progRes.data);
      setPending(actRes.data);
    } catch (err) {
      setError(extractErrorMessage(err, 'Failed to load manager dashboard.'));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadData();
  }, [loadData]);

  const inspectEmployee = async (empId) => {
    setError('');
    try {
      const { data } = await apiClient.get(`/manager/employees/${empId}`);
      setSelectedDetail(data);
    } catch (err) {
      setError(extractErrorMessage(err, 'Unable to load assigned employee details.'));
    }
  };

  const handleTaskAssigned = async (task) => {
    setFeedback(`Assigned custom onboarding task "${task.title}" to ${selectedDetail?.employee?.full_name || 'employee'}.`);
    await loadData();
    if (selectedDetail?.employee?.id) {
      await inspectEmployee(selectedDetail.employee.id);
    }
  };

  return (
    <Layout
      title="Manager Team Hub"
      subtitle="Monitor onboarding progress, assign custom team tasks, and track pending or overdue activities"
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

      {loading && !progress ? (
        <LoadingState message="Loading team onboarding metrics..." />
      ) : activeTab === 'overview' && progress ? (
        <div className="space-y-6">
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
            <StatCard
              title="Assigned Hires"
              value={progress.team_size}
              subtitle={`${progress.completed_employees} completed · ${employees.filter((e) => (e.joining_date || e.start_date || '') >= new Date().toISOString().slice(0, 10)).length} upcoming joiners`}
              icon={Users}
              accent="indigo"
            />
            <StatCard
              title="Team Avg Progress"
              value={`${progress.average_progress}%`}
              subtitle={`${progress.in_progress_employees} currently in progress`}
              icon={BarChart3}
              accent="emerald"
            />
            <StatCard
              title="Pending Items"
              value={(pending.pending_tasks?.length || 0) + (pending.pending_documents?.length || 0)}
              subtitle={`${pending.pending_tasks?.length || 0} tasks · ${pending.pending_documents?.length || 0} docs`}
              icon={Clock}
              accent="amber"
            />
          </div>

          <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-sm">
            <h2 className="text-sm font-semibold text-slate-900 mb-4">Assigned Team Onboarding</h2>
            {employees.length === 0 ? (
              <p className="text-xs text-slate-500">No employees are currently assigned to you.</p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead>
                    <tr className="border-b border-slate-200 text-slate-500">
                      <th className="pb-2.5 font-medium">Employee Name</th>
                      <th className="pb-2.5 font-medium">Department</th>
                      <th className="pb-2.5 font-medium">Joining Date</th>
                      <th className="pb-2.5 font-medium">Onboarding Progress</th>
                      <th className="pb-2.5 font-medium">Pending Tasks</th>
                      <th className="pb-2.5 font-medium">Document Verification</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {employees.map((emp) => (
                      <tr key={emp.id}>
                        <td className="py-3">
                          <p className="font-semibold text-slate-900">{emp.full_name}</p>
                          <p className="text-slate-500">{emp.designation || emp.job_title}</p>
                        </td>
                        <td className="py-3 text-slate-700">{emp.department}</td>
                        <td className="py-3 text-slate-700">
                          <span>{emp.joining_date || emp.start_date}</span>
                          {(emp.joining_date || emp.start_date || '') >= new Date().toISOString().slice(0, 10) && (
                            <span className="ml-1.5 px-1.5 py-0.5 rounded bg-indigo-50 text-indigo-700 text-[10px] font-medium">
                              Upcoming
                            </span>
                          )}
                        </td>
                        <td className="py-3 min-w-[140px]">
                          <div className="flex items-center gap-2">
                            <div className="flex-1 h-2 rounded-full bg-slate-100 overflow-hidden">
                              <div
                                className="h-full bg-indigo-600 rounded-full"
                                style={{ width: `${emp.onboarding_progress}%` }}
                              />
                            </div>
                            <span className="font-bold text-indigo-600">{emp.onboarding_progress}%</span>
                          </div>
                        </td>
                        <td className="py-3 font-medium text-amber-700">
                          {emp.task_stats.pending} pending
                          {emp.task_stats.overdue > 0 && (
                            <span className="ml-1.5 px-1.5 py-0.5 rounded bg-rose-50 text-rose-700 text-[10px] font-semibold">
                              {emp.task_stats.overdue} overdue
                            </span>
                          )}
                        </td>
                        <td className="py-3 text-slate-700">
                          {emp.document_stats.approved}/{emp.document_stats.total} verified (
                          {emp.document_stats.verification_progress ?? 0}%)
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>
      ) : activeTab === 'employees' ? (
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
          <div className="lg:col-span-2 bg-white rounded-xl border border-slate-200 p-5 shadow-sm">
            <h2 className="text-sm font-semibold text-slate-900 mb-4">
              Assigned Employees ({employees.length})
            </h2>
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="border-b border-slate-200 text-slate-500">
                    <th className="pb-2.5 font-medium">Employee</th>
                    <th className="pb-2.5 font-medium">Department</th>
                    <th className="pb-2.5 font-medium">Joining Date</th>
                    <th className="pb-2.5 font-medium">Tasks</th>
                    <th className="pb-2.5 font-medium">Progress</th>
                    <th className="pb-2.5 font-medium text-right">Details</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {employees.map((emp) => (
                    <tr key={emp.id}>
                      <td className="py-3">
                        <p className="font-semibold text-slate-900">{emp.full_name}</p>
                        <p className="text-slate-500">{emp.email}</p>
                      </td>
                      <td className="py-3 text-slate-700">{emp.department}</td>
                      <td className="py-3 text-slate-600">{emp.joining_date || emp.start_date}</td>
                      <td className="py-3 text-slate-600">
                        {emp.task_stats.completed}/{emp.task_stats.total} done
                      </td>
                      <td className="py-3 font-semibold text-indigo-600">{emp.onboarding_progress}%</td>
                      <td className="py-3 text-right">
                        <button
                          type="button"
                          onClick={() => inspectEmployee(emp.id)}
                          className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-slate-300 text-xs font-medium hover:bg-slate-50"
                        >
                          <Eye className="w-3.5 h-3.5" /> Inspect
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>

          <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-sm h-fit">
            <div className="flex items-center justify-between gap-2 mb-3">
              <h2 className="text-sm font-semibold text-slate-900">Employee Onboarding Detail</h2>
              {selectedDetail && (
                <button
                  type="button"
                  onClick={() => setAssignModalOpen(true)}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-semibold"
                >
                  <ClipboardPlus className="w-3.5 h-3.5" /> Assign Task
                </button>
              )}
            </div>
            {!selectedDetail ? (
              <p className="text-xs text-slate-500">
                Select an assigned employee to view their tasks, assign custom tasks, or review progress.
              </p>
            ) : (
              <div className="space-y-4 text-xs">
                <div className="pb-3 border-b border-slate-100 flex items-center justify-between gap-2">
                  <div>
                    <p className="text-sm font-bold text-slate-900">{selectedDetail.employee.full_name}</p>
                    <p className="text-slate-500">
                      {selectedDetail.employee.designation || selectedDetail.employee.job_title} ·{' '}
                      {selectedDetail.employee.department}
                    </p>
                  </div>
                  <div className="text-right">
                    <p className="text-sm font-bold text-indigo-600">
                      {selectedDetail.employee.onboarding_progress}%
                    </p>
                    <StatusBadge value={selectedDetail.employee.onboarding_status} />
                  </div>
                </div>
                <div>
                  <div className="flex items-center justify-between gap-2 mb-2">
                    <p className="font-semibold text-slate-700">
                      Tasks &amp; History ({selectedDetail.tasks.length})
                    </p>
                    <select
                      value={taskHistoryFilter}
                      onChange={(e) => setTaskHistoryFilter(e.target.value)}
                      className="px-2 py-1 rounded border border-slate-300 text-[11px] bg-white"
                      aria-label="Filter employee tasks"
                    >
                      <option value="all">All Tasks</option>
                      <option value="manager">Manager Assigned</option>
                      <option value="pending">Pending / Overdue</option>
                      <option value="completed">Completed History</option>
                    </select>
                  </div>
                  <div className="space-y-2 max-h-80 overflow-y-auto pr-1">
                    {selectedDetail.tasks
                      .filter((t) => {
                        if (taskHistoryFilter === 'manager') return t.assigned_by_role === 'MANAGER';
                        if (taskHistoryFilter === 'pending') return t.status !== 'completed';
                        if (taskHistoryFilter === 'completed') return t.status === 'completed';
                        return true;
                      })
                      .map((t) => (
                        <div key={t.id} className="p-2.5 rounded-lg bg-slate-50 border border-slate-100 space-y-1">
                          <div className="flex items-start justify-between gap-2">
                            <span className="font-semibold text-slate-800">{t.title}</span>
                            <StatusBadge value={t.status} />
                          </div>
                          {t.description && (
                            <p className="text-[11px] text-slate-600 line-clamp-2">{t.description}</p>
                          )}
                          <div className="flex flex-wrap items-center gap-1.5 text-[10px]">
                            <span
                              className={`px-1.5 py-0.5 rounded font-medium ${
                                t.assigned_by_role === 'MANAGER'
                                  ? 'bg-indigo-100 text-indigo-800'
                                  : t.assigned_by_role === 'HR'
                                    ? 'bg-purple-100 text-purple-800'
                                    : 'bg-slate-200 text-slate-700'
                              }`}
                            >
                              {t.assigned_by_role === 'MANAGER'
                                ? 'Manager Assigned'
                                : t.assigned_by_role === 'HR'
                                  ? 'HR Assigned'
                                  : 'Standard'}
                            </span>
                            <span className="text-slate-500">
                              {t.category} · Due {t.due_date}
                            </span>
                            {t.is_overdue && (
                              <span className="inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded bg-rose-100 text-rose-700 font-semibold">
                                <AlertTriangle className="w-2.5 h-2.5" /> Overdue
                              </span>
                            )}
                            {t.status === 'completed' && t.completed_at && (
                              <span className="text-emerald-700">
                                Completed {new Date(t.completed_at).toLocaleDateString()}
                              </span>
                            )}
                          </div>
                        </div>
                      ))}
                  </div>
                </div>
                <div>
                  <p className="font-semibold text-slate-700 mb-2">
                    Document Verification Summary ({selectedDetail.documents.length})
                  </p>
                  <p className="text-[11px] text-slate-500 mb-2">
                    Document contents, personal contact info, and bank details remain confidential to HR.
                  </p>
                  <div className="space-y-2">
                    {selectedDetail.documents.map((d) => (
                      <div key={d.id} className="p-2.5 rounded-lg bg-slate-50 flex justify-between gap-2">
                        <span className="font-medium text-slate-800">{d.doc_type || d.title}</span>
                        <StatusBadge value={d.status} />
                      </div>
                    ))}
                  </div>
                </div>
              </div>
            )}
          </div>
        </div>
      ) : activeTab === 'assistant' ? (
        <AIAssistantPanel />
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
          <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-sm">
            <h2 className="text-sm font-semibold text-slate-900 mb-4">
              Pending Team Tasks ({pending.pending_tasks.length})
            </h2>
            {pending.pending_tasks.length === 0 ? (
              <p className="text-xs text-slate-500">No pending team tasks.</p>
            ) : (
              <div className="space-y-3">
                {pending.pending_tasks.map((t) => (
                  <div
                    key={t.id}
                    className={`p-3 rounded-lg border flex justify-between gap-3 ${
                      t.is_overdue ? 'border-rose-200 bg-rose-50/30' : 'border-slate-200'
                    }`}
                  >
                    <div>
                      <div className="flex flex-wrap items-center gap-1.5">
                        <p className="text-xs font-semibold text-slate-900">{t.title}</p>
                        {t.assigned_by_role === 'MANAGER' && (
                          <span className="px-1.5 py-0.5 rounded bg-indigo-50 text-indigo-700 text-[10px] font-medium">
                            Manager Task
                          </span>
                        )}
                        {t.is_overdue && (
                          <span className="inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded bg-rose-100 text-rose-700 text-[10px] font-semibold">
                            <AlertTriangle className="w-2.5 h-2.5" /> Overdue
                          </span>
                        )}
                      </div>
                      <p className="text-[11px] text-slate-500 mt-0.5">
                        {t.employee_name} · {t.category} · Due {t.due_date}
                      </p>
                    </div>
                    <StatusBadge value={t.status} />
                  </div>
                ))}
              </div>
            )}
          </div>

          <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-sm">
            <h2 className="text-sm font-semibold text-slate-900 mb-4">
              Pending / Rejected Documents ({pending.pending_documents.length})
            </h2>
            {pending.pending_documents.length === 0 ? (
              <p className="text-xs text-slate-500">All submitted team documents are approved.</p>
            ) : (
              <div className="space-y-3">
                {pending.pending_documents.map((d) => (
                  <div key={d.id} className="p-3 rounded-lg border border-slate-200 flex justify-between gap-3">
                    <div>
                      <p className="text-xs font-semibold text-slate-900">{d.title}</p>
                      <p className="text-[11px] text-slate-500">
                        {d.employee_name} · {d.doc_type}
                      </p>
                    </div>
                    <StatusBadge value={d.status} />
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}

      <AssignTaskModal
        open={assignModalOpen}
        employee={selectedDetail?.employee}
        onClose={() => setAssignModalOpen(false)}
        onAssigned={handleTaskAssigned}
      />
    </Layout>
  );
}
