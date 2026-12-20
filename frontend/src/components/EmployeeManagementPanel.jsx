import { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  CheckCircle2,
  Download,
  Edit3,
  Eye,
  PlusCircle,
  Search,
  X,
  XCircle,
} from 'lucide-react';
import apiClient, { extractErrorMessage } from '../api/client';
import StatusBadge from './StatusBadge';

export default function EmployeeManagementPanel({ onDataChanged, onError, onFeedback }) {
  const [employees, setEmployees] = useState([]);
  const [managers, setManagers] = useState([]);
  const [searchQuery, setSearchQuery] = useState('');
  const [loading, setLoading] = useState(true);
  const [devSetupInfo, setDevSetupInfo] = useState(null);

  const [empForm, setEmpForm] = useState({
    full_name: '',
    email: '',
    phone: '',
    department: 'Engineering',
    designation: '',
    joining_date: '2026-12-21',
    location: 'Remote',
    manager_id: '',
    employment_status: 'onboarding',
    initial_password: '',
  });

  const [selectedDetail, setSelectedDetail] = useState(null);
  const [editingEmployee, setEditingEmployee] = useState(null);
  const [editForm, setEditForm] = useState({
    full_name: '',
    phone: '',
    department: '',
    designation: '',
    joining_date: '',
    location: '',
    manager_id: '',
    employment_status: 'onboarding',
  });
  const [docNotes, setDocNotes] = useState({});

  const loadDirectory = useCallback(async () => {
    setLoading(true);
    try {
      const [empRes, mgrRes] = await Promise.all([
        apiClient.get('/employees', {
          params: searchQuery.trim() ? { search: searchQuery.trim() } : {},
        }),
        apiClient.get('/employees/managers'),
      ]);
      setEmployees(empRes.data.employees || []);
      setManagers(mgrRes.data.managers || []);
    } catch (err) {
      onError?.(extractErrorMessage(err, 'Failed to load employees.'));
    } finally {
      setLoading(false);
    }
  }, [searchQuery, onError]);

  useEffect(() => {
    loadDirectory();
  }, [loadDirectory]);

  const handleCreateEmployee = async (e) => {
    e.preventDefault();
    onError?.('');
    onFeedback?.('');
    setDevSetupInfo(null);
    try {
      const payload = {
        full_name: empForm.full_name,
        email: empForm.email,
        phone: empForm.phone,
        department: empForm.department,
        designation: empForm.designation,
        joining_date: empForm.joining_date,
        location: empForm.location,
        manager_id: empForm.manager_id || null,
        employment_status: empForm.employment_status,
      };
      if (empForm.initial_password.trim()) {
        payload.initial_password = empForm.initial_password.trim();
      }
      const { data } = await apiClient.post('/employees', payload);
      onFeedback?.(
        `Created employee "${data.employee.full_name}" and auto-generated ${data.tasks_generated} onboarding tasks.`
      );
      if (data.dev_setup_token) {
        setDevSetupInfo({
          email: data.employee.email,
          token: data.dev_setup_token,
        });
      }
      setEmpForm({
        full_name: '',
        email: '',
        phone: '',
        department: 'Engineering',
        designation: '',
        joining_date: '2026-12-21',
        location: 'Remote',
        manager_id: '',
        employment_status: 'onboarding',
        initial_password: '',
      });
      await loadDirectory();
      await onDataChanged?.();
    } catch (err) {
      onError?.(extractErrorMessage(err, 'Failed to create employee profile.'));
    }
  };

  const handleInspectEmployee = async (empId) => {
    onError?.('');
    try {
      const { data } = await apiClient.get(`/employees/${empId}`);
      setSelectedDetail(data);
    } catch (err) {
      onError?.(extractErrorMessage(err, 'Failed to fetch employee details.'));
    }
  };

  const openEditEmployee = (emp) => {
    setEditingEmployee(emp);
    setEditForm({
      full_name: emp.full_name || '',
      phone: emp.phone || '',
      department: emp.department || '',
      designation: emp.designation || emp.job_title || '',
      joining_date: emp.joining_date || emp.start_date || '',
      location: emp.location || 'Remote',
      manager_id: emp.manager_id || '',
      employment_status: emp.employment_status || 'onboarding',
    });
  };

  const handleSaveEmployeeEdit = async (e) => {
    e.preventDefault();
    if (!editingEmployee) return;
    onError?.('');
    onFeedback?.('');
    try {
      await apiClient.put(`/employees/${editingEmployee.id}`, {
        ...editForm,
        manager_id: editForm.manager_id || '',
      });
      onFeedback?.(`Updated employee "${editForm.full_name}".`);
      const editedId = editingEmployee.id;
      setEditingEmployee(null);
      await loadDirectory();
      await onDataChanged?.();
      if (selectedDetail?.employee?.id === editedId) {
        await handleInspectEmployee(editedId);
      }
    } catch (err) {
      onError?.(extractErrorMessage(err, 'Failed to update employee.'));
    }
  };

  const handleUpdateTaskStatus = async (taskId, newStatus) => {
    onError?.('');
    onFeedback?.('');
    try {
      await apiClient.put(`/onboarding/tasks/${taskId}`, { status: newStatus });
      onFeedback?.(`Task status updated to "${newStatus.replace('_', ' ')}".`);
      await loadDirectory();
      await onDataChanged?.();
      if (selectedDetail?.employee?.id) {
        await handleInspectEmployee(selectedDetail.employee.id);
      }
    } catch (err) {
      onError?.(extractErrorMessage(err, 'Failed to update task status.'));
    }
  };

  const handleVerifyDocument = async (docId, status) => {
    const note = (docNotes[docId] || '').trim();
    if (status === 'rejected' && !note) {
      onError?.('Please enter a rejection reason before rejecting a document.');
      return;
    }
    onError?.('');
    onFeedback?.('');
    try {
      await apiClient.put(`/documents/${docId}/verify`, {
        status,
        reason: note,
        review_notes: note,
      });
      onFeedback?.(`Document ${status}.`);
      await loadDirectory();
      await onDataChanged?.();
      if (selectedDetail?.employee?.id) {
        await handleInspectEmployee(selectedDetail.employee.id);
      }
    } catch (err) {
      onError?.(extractErrorMessage(err, 'Failed to verify document.'));
    }
  };

  const handleDownloadDoc = async (doc) => {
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
      onError?.(extractErrorMessage(err, 'Could not download document.'));
    }
  };

  return (
    <div className="space-y-6">
      {devSetupInfo && (
        <div className="rounded-lg bg-indigo-50 border border-indigo-200 px-4 py-3 text-xs text-indigo-900">
          <p className="font-semibold">
            Development Account Activation Link for {devSetupInfo.email}:
          </p>
          <div className="mt-1 flex flex-wrap items-center gap-3">
            <span className="font-mono break-all">/setup-password?token={devSetupInfo.token}</span>
            <Link
              to={`/setup-password?token=${encodeURIComponent(devSetupInfo.token)}`}
              className="font-semibold text-indigo-700 underline hover:text-indigo-800"
            >
              Open Setup Page
            </Link>
          </div>
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-sm h-fit">
          <h2 className="text-sm font-semibold text-slate-900 flex items-center gap-2 mb-4">
            <PlusCircle className="w-4 h-4 text-indigo-600" />
            Create New Employee
          </h2>
          <form onSubmit={handleCreateEmployee} className="space-y-3">
            <input
              type="text"
              required
              placeholder="Full Name"
              value={empForm.full_name}
              onChange={(e) => setEmpForm({ ...empForm, full_name: e.target.value })}
              className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
            />
            <input
              type="email"
              required
              placeholder="Work Email"
              value={empForm.email}
              onChange={(e) => setEmpForm({ ...empForm, email: e.target.value })}
              className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
            />
            <div className="grid grid-cols-2 gap-2">
              <input
                type="text"
                placeholder="Phone (optional)"
                value={empForm.phone}
                onChange={(e) => setEmpForm({ ...empForm, phone: e.target.value })}
                className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
              />
              <input
                type="text"
                placeholder="Location"
                value={empForm.location}
                onChange={(e) => setEmpForm({ ...empForm, location: e.target.value })}
                className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
              />
            </div>
            <div className="grid grid-cols-2 gap-2">
              <input
                type="text"
                required
                placeholder="Department"
                value={empForm.department}
                onChange={(e) => setEmpForm({ ...empForm, department: e.target.value })}
                className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
              />
              <input
                type="text"
                required
                placeholder="Designation"
                value={empForm.designation}
                onChange={(e) => setEmpForm({ ...empForm, designation: e.target.value })}
                className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
              />
            </div>
            <div className="grid grid-cols-2 gap-2">
              <div>
                <label className="block text-[11px] text-slate-500 mb-0.5">Joining Date</label>
                <input
                  type="date"
                  required
                  value={empForm.joining_date}
                  onChange={(e) => setEmpForm({ ...empForm, joining_date: e.target.value })}
                  className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
                />
              </div>
              <div>
                <label className="block text-[11px] text-slate-500 mb-0.5">Employment Status</label>
                <select
                  value={empForm.employment_status}
                  onChange={(e) => setEmpForm({ ...empForm, employment_status: e.target.value })}
                  className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm bg-white"
                >
                  <option value="onboarding">Onboarding</option>
                  <option value="probation">Probation</option>
                  <option value="active">Active</option>
                </select>
              </div>
            </div>
            <select
              value={empForm.manager_id}
              onChange={(e) => setEmpForm({ ...empForm, manager_id: e.target.value })}
              className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm bg-white"
            >
              <option value="">Assign Manager (Optional)</option>
              {managers.map((m) => (
                <option key={m.id} value={m.id}>
                  {m.full_name} ({m.email})
                </option>
              ))}
            </select>
            <input
              type="password"
              minLength={8}
              placeholder="Initial Password (leave blank for setup token)"
              value={empForm.initial_password}
              onChange={(e) => setEmpForm({ ...empForm, initial_password: e.target.value })}
              className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
            />
            <button
              type="submit"
              className="w-full py-2.5 rounded-lg bg-indigo-600 hover:bg-indigo-700 text-white text-sm font-semibold"
            >
              Create Employee &amp; Checklist
            </button>
          </form>
        </div>

        <div className="lg:col-span-2 bg-white rounded-xl border border-slate-200 p-5 shadow-sm">
          <div className="flex flex-wrap items-center justify-between gap-3 mb-4">
            <h2 className="text-sm font-semibold text-slate-900">
              Employee Directory ({employees.length})
            </h2>
            <div className="relative w-full sm:w-64">
              <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
              <input
                type="text"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="Search by name or email..."
                className="w-full pl-9 pr-3 py-1.5 rounded-lg border border-slate-300 text-xs focus:outline-none focus:ring-2 focus:ring-indigo-500"
              />
            </div>
          </div>

          {loading ? (
            <p className="text-xs text-slate-500 py-6 text-center">Loading employees...</p>
          ) : employees.length === 0 ? (
            <p className="text-xs text-slate-500 py-6 text-center">No matching employees found.</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="border-b border-slate-200 text-slate-500">
                    <th className="pb-2.5 font-medium">Employee</th>
                    <th className="pb-2.5 font-medium">Dept &amp; Designation</th>
                    <th className="pb-2.5 font-medium">Joining &amp; Manager</th>
                    <th className="pb-2.5 font-medium">Completion</th>
                    <th className="pb-2.5 font-medium">Status</th>
                    <th className="pb-2.5 font-medium text-right">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {employees.map((emp) => (
                    <tr key={emp.id}>
                      <td className="py-3">
                        <p className="font-semibold text-slate-900">{emp.full_name}</p>
                        <p className="text-slate-500">{emp.email}</p>
                        {emp.phone && <p className="text-[11px] text-slate-400">{emp.phone}</p>}
                      </td>
                      <td className="py-3">
                        <p className="font-medium text-slate-800">{emp.designation || emp.job_title}</p>
                        <p className="text-slate-500">{emp.department}</p>
                      </td>
                      <td className="py-3">
                        <p className="text-slate-700">{emp.joining_date || emp.start_date}</p>
                        <p className="text-slate-500">{emp.manager_name}</p>
                      </td>
                      <td className="py-3 font-semibold text-indigo-600">
                        {emp.onboarding_progress}% ({emp.task_stats?.completed || 0}/
                        {emp.task_stats?.total || 0})
                      </td>
                      <td className="py-3">
                        <StatusBadge value={emp.employment_status || emp.onboarding_status} />
                      </td>
                      <td className="py-3 text-right whitespace-nowrap space-x-1.5">
                        <button
                          type="button"
                          onClick={() => handleInspectEmployee(emp.id)}
                          className="inline-flex items-center gap-1 px-2 py-1 rounded border border-slate-300 text-[11px] font-medium hover:bg-slate-50"
                        >
                          <Eye className="w-3 h-3" /> Details
                        </button>
                        <button
                          type="button"
                          onClick={() => openEditEmployee(emp)}
                          className="inline-flex items-center gap-1 px-2 py-1 rounded border border-indigo-200 text-indigo-700 text-[11px] font-medium hover:bg-indigo-50"
                        >
                          <Edit3 className="w-3 h-3" /> Edit
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </div>

      {editingEmployee && (
        <div className="bg-white rounded-xl border border-indigo-200 p-5 shadow-sm">
          <div className="flex items-center justify-between mb-4">
            <h3 className="text-sm font-semibold text-slate-900">
              Edit Employee — {editingEmployee.full_name}
            </h3>
            <button
              type="button"
              onClick={() => setEditingEmployee(null)}
              className="p-1 text-slate-400 hover:text-slate-600"
              aria-label="Close edit form"
            >
              <X className="w-4 h-4" />
            </button>
          </div>
          <form onSubmit={handleSaveEmployeeEdit} className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
            <input
              type="text"
              required
              placeholder="Full Name"
              value={editForm.full_name}
              onChange={(e) => setEditForm({ ...editForm, full_name: e.target.value })}
              className="px-3 py-2 rounded-lg border border-slate-300 text-sm"
            />
            <input
              type="text"
              placeholder="Phone"
              value={editForm.phone}
              onChange={(e) => setEditForm({ ...editForm, phone: e.target.value })}
              className="px-3 py-2 rounded-lg border border-slate-300 text-sm"
            />
            <input
              type="text"
              required
              placeholder="Department"
              value={editForm.department}
              onChange={(e) => setEditForm({ ...editForm, department: e.target.value })}
              className="px-3 py-2 rounded-lg border border-slate-300 text-sm"
            />
            <input
              type="text"
              required
              placeholder="Designation"
              value={editForm.designation}
              onChange={(e) => setEditForm({ ...editForm, designation: e.target.value })}
              className="px-3 py-2 rounded-lg border border-slate-300 text-sm"
            />
            <input
              type="text"
              placeholder="Location"
              value={editForm.location}
              onChange={(e) => setEditForm({ ...editForm, location: e.target.value })}
              className="px-3 py-2 rounded-lg border border-slate-300 text-sm"
            />
            <input
              type="date"
              required
              value={editForm.joining_date}
              onChange={(e) => setEditForm({ ...editForm, joining_date: e.target.value })}
              className="px-3 py-2 rounded-lg border border-slate-300 text-sm"
            />
            <select
              value={editForm.manager_id}
              onChange={(e) => setEditForm({ ...editForm, manager_id: e.target.value })}
              className="px-3 py-2 rounded-lg border border-slate-300 text-sm bg-white"
            >
              <option value="">Unassigned Manager</option>
              {managers.map((m) => (
                <option key={m.id} value={m.id}>
                  {m.full_name}
                </option>
              ))}
            </select>
            <select
              value={editForm.employment_status}
              onChange={(e) => setEditForm({ ...editForm, employment_status: e.target.value })}
              className="px-3 py-2 rounded-lg border border-slate-300 text-sm bg-white"
            >
              <option value="onboarding">Onboarding</option>
              <option value="probation">Probation</option>
              <option value="active">Active</option>
              <option value="on_leave">On Leave</option>
              <option value="inactive">Inactive</option>
            </select>
            <button
              type="submit"
              className="sm:col-span-2 lg:col-span-4 py-2 px-4 rounded-lg bg-indigo-600 hover:bg-indigo-700 text-white text-sm font-semibold"
            >
              Save Changes
            </button>
          </form>
        </div>
      )}

      {selectedDetail && (
        <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-sm">
          <div className="flex items-start justify-between gap-4 pb-4 border-b border-slate-100">
            <div>
              <div className="flex flex-wrap items-center gap-2">
                <h3 className="text-base font-bold text-slate-900">
                  {selectedDetail.employee.full_name}
                </h3>
                <StatusBadge value={selectedDetail.employee.employment_status} />
                <StatusBadge value={selectedDetail.employee.account_status} />
              </div>
              <p className="text-xs text-slate-500 mt-1">
                {selectedDetail.employee.email} · {selectedDetail.employee.phone || 'No phone'} ·{' '}
                {selectedDetail.employee.designation || selectedDetail.employee.job_title} (
                {selectedDetail.employee.department}) · Joined{' '}
                {selectedDetail.employee.joining_date || selectedDetail.employee.start_date}
              </p>
              <p className="text-xs text-slate-600 mt-1">
                Manager: {selectedDetail.employee.manager_name} · Location:{' '}
                {selectedDetail.employee.location || 'Remote'} · Completion:{' '}
                <span className="font-bold text-indigo-600">
                  {selectedDetail.employee.onboarding_progress}%
                </span>
              </p>
            </div>
            <button
              type="button"
              onClick={() => setSelectedDetail(null)}
              className="p-1 text-slate-400 hover:text-slate-600"
              aria-label="Close details"
            >
              <X className="w-4 h-4" />
            </button>
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4 mt-4 text-xs">
            <div className="p-3.5 rounded-lg bg-slate-50 border border-slate-100 space-y-1">
              <p className="font-semibold uppercase tracking-wider text-[11px] text-slate-500">
                Personal &amp; Emergency Details
              </p>
              <p className="text-slate-700">
                Personal Email: {selectedDetail.employee.personal_email || 'Not submitted'} · DOB:{' '}
                {selectedDetail.employee.date_of_birth || 'Not submitted'}
              </p>
              <p className="text-slate-700">
                Current Address:{' '}
                {selectedDetail.employee.current_address ||
                  selectedDetail.employee.address ||
                  'Not submitted'}
              </p>
              <p className="text-slate-700">
                Permanent Address:{' '}
                {selectedDetail.employee.permanent_address || 'Not submitted'}
              </p>
              <p className="text-slate-700">
                Emergency Contact:{' '}
                {selectedDetail.employee.emergency_contact_name
                  ? `${selectedDetail.employee.emergency_contact_name} (${selectedDetail.employee.emergency_contact_relationship || 'Contact'}) · ${selectedDetail.employee.emergency_contact_phone || ''}`
                  : selectedDetail.employee.emergency_contact || 'Not submitted'}
              </p>
            </div>

            <div className="p-3.5 rounded-lg bg-slate-50 border border-slate-100 space-y-1">
              <p className="font-semibold uppercase tracking-wider text-[11px] text-slate-500">
                Payroll Bank Details (Masked)
              </p>
              {selectedDetail.employee.bank_details ? (
                <>
                  <p className="font-semibold text-slate-800">
                    {selectedDetail.employee.bank_details.bank_name} —{' '}
                    <span className="font-mono">
                      {selectedDetail.employee.bank_details.account_number_masked}
                    </span>
                  </p>
                  <p className="text-slate-700">
                    Holder: {selectedDetail.employee.bank_details.account_holder_name} · Type:{' '}
                    {selectedDetail.employee.bank_details.account_type}
                  </p>
                  <p className="text-slate-700">
                    IFSC:{' '}
                    <span className="font-mono">
                      {selectedDetail.employee.bank_details.ifsc_code}
                    </span>{' '}
                    · Branch: {selectedDetail.employee.bank_details.branch_name}
                  </p>
                </>
              ) : selectedDetail.employee.bank_name ? (
                <p className="text-slate-700">
                  {selectedDetail.employee.bank_name} (XXXX
                  {selectedDetail.employee.bank_account_last4 || '****'})
                </p>
              ) : (
                <p className="text-slate-500">Bank details not submitted yet.</p>
              )}
            </div>
          </div>

          {selectedDetail.policy_acknowledgements &&
            selectedDetail.policy_acknowledgements.length > 0 && (
              <div className="mt-4">
                <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-500 mb-2">
                  Policy Acknowledgements ({selectedDetail.policy_acknowledgements.length})
                </h4>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 text-xs">
                  {selectedDetail.policy_acknowledgements.map((pa) => (
                    <div
                      key={`${pa.policy_id}-${pa.policy_version}`}
                      className="p-2.5 rounded-lg bg-slate-50 border border-slate-100 flex items-center justify-between gap-2"
                    >
                      <div>
                        <p className="font-medium text-slate-800">
                          {pa.title} (v{pa.policy_version})
                        </p>
                        <p className="text-[11px] text-slate-500">
                          {pa.acknowledged && pa.acknowledged_at
                            ? `Acknowledged ${new Date(pa.acknowledged_at).toLocaleString()}`
                            : 'Pending acknowledgement'}
                        </p>
                      </div>
                      <StatusBadge value={pa.acknowledged ? 'approved' : 'pending'} />
                    </div>
                  ))}
                </div>
              </div>
            )}

          <div className="grid grid-cols-1 lg:grid-cols-2 gap-6 mt-4">
            <div>
              <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-500 mb-2">
                Onboarding Checklist ({selectedDetail.tasks.length})
              </h4>
              <div className="space-y-2">
                {selectedDetail.tasks.map((t) => (
                  <div
                    key={t.id}
                    className="p-3 rounded-lg bg-slate-50 border border-slate-100 flex flex-wrap items-center justify-between gap-2 text-xs"
                  >
                    <div>
                      <p className="font-semibold text-slate-800">{t.title}</p>
                      <p className="text-[11px] text-slate-500">
                        Due {t.due_date}
                        {t.created_at
                          ? ` · Created ${new Date(t.created_at).toLocaleDateString()}`
                          : ''}
                      </p>
                      {t.submission_notes && (
                        <p className="text-[11px] text-slate-600 mt-0.5">
                          Note: {t.submission_notes}
                        </p>
                      )}
                    </div>
                    <div className="flex items-center gap-2">
                      <StatusBadge value={t.status} />
                      <select
                        value={t.status}
                        onChange={(e) => handleUpdateTaskStatus(t.id, e.target.value)}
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
                ))}
              </div>
            </div>

            <div>
              <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-500 mb-2">
                Submitted Documents ({selectedDetail.documents.length})
              </h4>
              {selectedDetail.documents.length === 0 ? (
                <p className="text-xs text-slate-500">No documents uploaded yet.</p>
              ) : (
                <div className="space-y-2">
                  {selectedDetail.documents.map((d) => (
                    <div
                      key={d.id}
                      className="p-3 rounded-lg bg-slate-50 border border-slate-100 space-y-2 text-xs"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <div>
                          <p className="font-semibold text-slate-800">{d.title}</p>
                          <p className="text-[11px] text-slate-500">
                            {d.doc_type} · {d.file_name}
                          </p>
                        </div>
                        <StatusBadge value={d.status} />
                      </div>
                      {(d.submission_notes || d.rejection_reason || d.review_notes) && (
                        <div className="space-y-0.5 text-[11px]">
                          {d.submission_notes && (
                            <p className="text-indigo-700">Employee Note: {d.submission_notes}</p>
                          )}
                          {(d.rejection_reason || d.review_notes) && (
                            <p className="text-slate-600">
                              Review Notes: {d.rejection_reason || d.review_notes}
                            </p>
                          )}
                        </div>
                      )}
                      <div className="flex flex-wrap items-center gap-1.5">
                        <button
                          type="button"
                          onClick={() => handleDownloadDoc(d)}
                          className="inline-flex items-center gap-1 px-2 py-1 rounded border border-slate-300 bg-white text-[11px] font-medium hover:bg-slate-50"
                        >
                          <Download className="w-3 h-3" /> Download
                        </button>
                        <input
                          type="text"
                          placeholder="Reason / note"
                          value={docNotes[d.id] || ''}
                          onChange={(e) => setDocNotes({ ...docNotes, [d.id]: e.target.value })}
                          className="px-2 py-1 rounded border border-slate-300 bg-white text-[11px] w-36"
                        />
                        <button
                          type="button"
                          onClick={() => handleVerifyDocument(d.id, 'approved')}
                          className="inline-flex items-center gap-1 px-2 py-1 rounded bg-emerald-600 hover:bg-emerald-700 text-white text-[11px] font-medium"
                        >
                          <CheckCircle2 className="w-3 h-3" /> Approve
                        </button>
                        <button
                          type="button"
                          onClick={() => handleVerifyDocument(d.id, 'rejected')}
                          className="inline-flex items-center gap-1 px-2 py-1 rounded bg-rose-600 hover:bg-rose-700 text-white text-[11px] font-medium"
                        >
                          <XCircle className="w-3 h-3" /> Reject
                        </button>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
