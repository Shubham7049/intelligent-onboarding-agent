import { useCallback, useEffect, useState } from 'react';
import {
  Activity,
  BarChart3,
  Bot,
  CheckCircle2,
  Database,
  Shield,
  UserCheck,
  UserPlus,
  Users,
  UserX,
} from 'lucide-react';
import apiClient, { extractErrorMessage } from '../api/client';
import AIAssistantPanel from '../components/AIAssistantPanel';
import ConfirmDialog from '../components/ConfirmDialog';
import EmployeeManagementPanel from '../components/EmployeeManagementPanel';
import Layout from '../components/Layout';
import LoadingState from '../components/LoadingState';
import StatCard from '../components/StatCard';
import StatusBadge from '../components/StatusBadge';
import { useAuth } from '../context/AuthContext';

const NAV_ITEMS = [
  { id: 'overview', label: 'System Overview', icon: BarChart3 },
  { id: 'users', label: 'User Accounts', icon: Users },
  { id: 'employees', label: 'Employee Management', icon: UserCheck },
  { id: 'assistant', label: 'AI Assistant', icon: Bot },
];

export default function AdminDashboard() {
  const { user: currentUser } = useAuth();
  const [activeTab, setActiveTab] = useState('overview');
  const [stats, setStats] = useState(null);
  const [users, setUsers] = useState([]);
  const [roleFilter, setRoleFilter] = useState('');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [feedback, setFeedback] = useState('');

  const [form, setForm] = useState({
    full_name: '',
    email: '',
    password: '',
    role: 'HR',
  });
  const [creating, setCreating] = useState(false);
  const [confirmUser, setConfirmUser] = useState(null);

  const loadData = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const [statsRes, usersRes] = await Promise.all([
        apiClient.get('/admin/stats'),
        apiClient.get('/admin/users', { params: roleFilter ? { role: roleFilter } : {} }),
      ]);
      setStats(statsRes.data);
      setUsers(usersRes.data.users || []);
    } catch (err) {
      setError(extractErrorMessage(err, 'Failed to load admin data.'));
    } finally {
      setLoading(false);
    }
  }, [roleFilter]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  const handleCreateUser = async (e) => {
    e.preventDefault();
    setCreating(true);
    setError('');
    setFeedback('');
    try {
      await apiClient.post('/admin/users', form);
      setFeedback(`Created ${form.role} account for ${form.email}.`);
      setForm({ full_name: '', email: '', password: '', role: 'HR' });
      await loadData();
    } catch (err) {
      setError(extractErrorMessage(err, 'Failed to create user.'));
    } finally {
      setCreating(false);
    }
  };

  const toggleStatus = async (targetUser) => {
    setError('');
    setFeedback('');
    try {
      await apiClient.patch(`/admin/users/${targetUser.id}/status`, {
        is_active: !targetUser.is_active,
      });
      setFeedback(
        `${targetUser.full_name} is now ${!targetUser.is_active ? 'active' : 'deactivated'}.`
      );
      await loadData();
    } catch (err) {
      setError(extractErrorMessage(err, 'Unable to update user status.'));
    }
  };

  return (
    <Layout
      title="Admin Console"
      subtitle="System governance, user provisioning, and audit telemetry"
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
          {feedback}
        </div>
      )}

      {loading && !stats ? (
        <LoadingState message="Loading system statistics..." />
      ) : activeTab === 'overview' && stats ? (
        <div className="space-y-6">
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
            <StatCard
              title="Total Users"
              value={stats.users.total}
              subtitle={`${stats.users.active} active · ${stats.users.inactive} inactive`}
              icon={Users}
              accent="indigo"
            />
            <StatCard
              title="HR & Managers"
              value={(stats.users.by_role.HR || 0) + (stats.users.by_role.MANAGER || 0)}
              subtitle={`${stats.users.by_role.HR || 0} HR · ${stats.users.by_role.MANAGER || 0} Managers`}
              icon={Shield}
              accent="amber"
            />
            <StatCard
              title="Employee Profiles"
              value={stats.collections.employees}
              subtitle={`${stats.collections.onboarding_tasks} tasks · ${stats.collections.documents} docs`}
              icon={UserCheck}
              accent="emerald"
            />
            <StatCard
              title="Audit Events"
              value={stats.collections.audit_logs}
              subtitle={`${stats.collections.policies} indexed policies`}
              icon={Database}
              accent="slate"
            />
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
            <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-sm">
              <h2 className="text-sm font-semibold text-slate-900 mb-4">Users by Role</h2>
              <div className="space-y-3">
                {['ADMIN', 'HR', 'MANAGER', 'EMPLOYEE'].map((role) => {
                  const count = stats.users.by_role[role] || 0;
                  const pct = stats.users.total ? Math.round((count / stats.users.total) * 100) : 0;
                  return (
                    <div key={role}>
                      <div className="flex items-center justify-between text-xs mb-1">
                        <StatusBadge value={role} />
                        <span className="font-semibold text-slate-700">
                          {count} ({pct}%)
                        </span>
                      </div>
                      <div className="h-2 rounded-full bg-slate-100 overflow-hidden">
                        <div className="h-full bg-indigo-600 rounded-full" style={{ width: `${pct}%` }} />
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>

            <div className="lg:col-span-2 bg-white rounded-xl border border-slate-200 p-5 shadow-sm">
              <div className="flex items-center justify-between mb-4">
                <h2 className="text-sm font-semibold text-slate-900 flex items-center gap-2">
                  <Activity className="w-4 h-4 text-indigo-600" />
                  Recent Audit Logs
                </h2>
              </div>
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead>
                    <tr className="border-b border-slate-200 text-slate-500">
                      <th className="pb-2 font-medium">Action</th>
                      <th className="pb-2 font-medium">Actor</th>
                      <th className="pb-2 font-medium">Role</th>
                      <th className="pb-2 font-medium">Time (UTC)</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {(stats.recent_audit_logs || []).map((log) => (
                      <tr key={log.id}>
                        <td className="py-2.5 font-medium text-slate-800">{log.action}</td>
                        <td className="py-2.5 text-slate-600">{log.actor_email}</td>
                        <td className="py-2.5">
                          <StatusBadge value={log.actor_role} />
                        </td>
                        <td className="py-2.5 text-slate-500">
                          {log.created_at ? new Date(log.created_at).toLocaleString() : '-'}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          </div>

          <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-sm">
            <div className="flex flex-wrap items-center justify-between gap-3 mb-4">
              <div>
                <h2 className="text-sm font-semibold text-slate-900 flex items-center gap-2">
                  <UserCheck className="w-4 h-4 text-indigo-600" />
                  HR Assignment &amp; Workload
                </h2>
                <p className="text-xs text-slate-500 mt-0.5">
                  Per-representative employee ownership and pending document verification queues
                </p>
              </div>
              <div className="flex items-center gap-2.5">
                <span
                  className={`inline-flex items-center px-2.5 py-1 rounded-full text-xs font-semibold border ${
                    (stats.hr_workload?.unassigned_employees || 0) > 0
                      ? 'bg-amber-50 text-amber-800 border-amber-200'
                      : 'bg-emerald-50 text-emerald-700 border-emerald-200'
                  }`}
                >
                  Unassigned Employees: {stats.hr_workload?.unassigned_employees || 0}
                </span>
                <button
                  type="button"
                  onClick={() => setActiveTab('employees')}
                  className="px-3 py-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-semibold transition-colors"
                >
                  Manage Assignments
                </button>
              </div>
            </div>

            {!stats.hr_workload?.hr_representatives?.length ? (
              <p className="text-xs text-slate-500 py-4 text-center">
                No HR representatives found. Create an HR account in the User Accounts tab to assign employees.
              </p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead>
                    <tr className="border-b border-slate-200 text-slate-500">
                      <th className="pb-2.5 font-medium">HR Representative</th>
                      <th className="pb-2.5 font-medium">Status</th>
                      <th className="pb-2.5 font-medium">Assigned Employees</th>
                      <th className="pb-2.5 font-medium">Pending Document Verifications</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {stats.hr_workload.hr_representatives.map((hr) => (
                      <tr key={hr.id}>
                        <td className="py-3">
                          <p className="font-semibold text-slate-900">{hr.full_name}</p>
                          <p className="text-slate-500">{hr.email}</p>
                        </td>
                        <td className="py-3">
                          <StatusBadge value={hr.is_active ? 'active' : 'inactive'} />
                        </td>
                        <td className="py-3 font-semibold text-slate-800">
                          {hr.assigned_employees}
                        </td>
                        <td className="py-3">
                          <span
                            className={`font-semibold ${
                              hr.pending_documents > 0 ? 'text-amber-700' : 'text-slate-600'
                            }`}
                          >
                            {hr.pending_documents}
                          </span>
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
        <EmployeeManagementPanel
          onDataChanged={loadData}
          onError={setError}
          onFeedback={setFeedback}
        />
      ) : activeTab === 'assistant' ? (
        <AIAssistantPanel />
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
          <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-sm h-fit">
            <h2 className="text-sm font-semibold text-slate-900 flex items-center gap-2 mb-4">
              <UserPlus className="w-4 h-4 text-indigo-600" />
              Create HR / Manager Account
            </h2>
            <form onSubmit={handleCreateUser} className="space-y-3.5">
              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1">Full Name</label>
                <input
                  type="text"
                  required
                  value={form.full_name}
                  onChange={(e) => setForm({ ...form, full_name: e.target.value })}
                  placeholder="e.g. Sarah Jenkins"
                  className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm focus:ring-2 focus:ring-indigo-500 focus:outline-none"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1">Email</label>
                <input
                  type="email"
                  required
                  value={form.email}
                  onChange={(e) => setForm({ ...form, email: e.target.value })}
                  placeholder="sarah@company.com"
                  className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm focus:ring-2 focus:ring-indigo-500 focus:outline-none"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1">Role</label>
                <select
                  value={form.role}
                  onChange={(e) => setForm({ ...form, role: e.target.value })}
                  className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm bg-white focus:ring-2 focus:ring-indigo-500 focus:outline-none"
                >
                  <option value="HR">HR</option>
                  <option value="MANAGER">MANAGER</option>
                  <option value="EMPLOYEE">EMPLOYEE</option>
                </select>
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1">
                  Initial Password (min 8 chars)
                </label>
                <input
                  type="password"
                  required
                  minLength={8}
                  value={form.password}
                  onChange={(e) => setForm({ ...form, password: e.target.value })}
                  placeholder="Strong password"
                  className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm focus:ring-2 focus:ring-indigo-500 focus:outline-none"
                />
              </div>
              <button
                type="submit"
                disabled={creating}
                className="w-full py-2.5 rounded-lg bg-indigo-600 hover:bg-indigo-700 disabled:opacity-60 text-white text-sm font-semibold transition-colors"
              >
                {creating ? 'Creating...' : 'Create Account'}
              </button>
            </form>
          </div>

          <div className="lg:col-span-2 bg-white rounded-xl border border-slate-200 p-5 shadow-sm">
            <div className="flex flex-wrap items-center justify-between gap-3 mb-4">
              <h2 className="text-sm font-semibold text-slate-900">User Directory ({users.length})</h2>
              <select
                value={roleFilter}
                onChange={(e) => setRoleFilter(e.target.value)}
                className="px-3 py-1.5 rounded-lg border border-slate-300 text-xs bg-white"
              >
                <option value="">All Roles</option>
                <option value="ADMIN">ADMIN</option>
                <option value="HR">HR</option>
                <option value="MANAGER">MANAGER</option>
                <option value="EMPLOYEE">EMPLOYEE</option>
              </select>
            </div>

            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="border-b border-slate-200 text-slate-500">
                    <th className="pb-2.5 font-medium">User</th>
                    <th className="pb-2.5 font-medium">Role</th>
                    <th className="pb-2.5 font-medium">Status</th>
                    <th className="pb-2.5 font-medium text-right">Action</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {users.map((u) => (
                    <tr key={u.id}>
                      <td className="py-3">
                        <p className="font-semibold text-slate-900">{u.full_name}</p>
                        <p className="text-slate-500">{u.email}</p>
                      </td>
                      <td className="py-3">
                        <StatusBadge value={u.role} />
                      </td>
                      <td className="py-3">
                        <StatusBadge value={u.is_active ? 'active' : 'inactive'} />
                      </td>
                      <td className="py-3 text-right">
                        {u.id !== currentUser?.id ? (
                          <button
                            type="button"
                            onClick={() => setConfirmUser(u)}
                            className={`inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg text-xs font-medium border transition-colors ${
                              u.is_active
                                ? 'border-rose-200 text-rose-700 hover:bg-rose-50'
                                : 'border-emerald-200 text-emerald-700 hover:bg-emerald-50'
                            }`}
                          >
                            {u.is_active ? (
                              <>
                                <UserX className="w-3.5 h-3.5" /> Deactivate
                              </>
                            ) : (
                              <>
                                <UserCheck className="w-3.5 h-3.5" /> Activate
                              </>
                            )}
                          </button>
                        ) : (
                          <span className="text-[11px] text-slate-400">Current Admin</span>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}

      <ConfirmDialog
        open={Boolean(confirmUser)}
        title={confirmUser?.is_active ? 'Deactivate User Account' : 'Activate User Account'}
        message={
          confirmUser?.is_active
            ? `Are you sure you want to deactivate ${confirmUser?.full_name} (${confirmUser?.email})? They will immediately lose portal access.`
            : `Reactivate ${confirmUser?.full_name} (${confirmUser?.email})?`
        }
        confirmLabel={confirmUser?.is_active ? 'Deactivate' : 'Activate'}
        tone={confirmUser?.is_active ? 'danger' : 'primary'}
        onCancel={() => setConfirmUser(null)}
        onConfirm={async () => {
          const target = confirmUser;
          setConfirmUser(null);
          if (target) await toggleStatus(target);
        }}
      />
    </Layout>
  );
}
