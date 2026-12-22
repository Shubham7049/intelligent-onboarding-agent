import { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  Edit3,
  Eye,
  PlusCircle,
  Search,
  UserCheck,
  X,
} from 'lucide-react';
import apiClient, { extractBlobErrorMessage, extractErrorMessage } from '../api/client';
import { useAuth } from '../context/AuthContext';
import ConfirmDialog from './ConfirmDialog';
import EmployeeDetailPanel from './EmployeeDetailPanel';
import StatusBadge from './StatusBadge';

export default function EmployeeManagementPanel({ onDataChanged, onError, onFeedback }) {
  const { user: currentUser } = useAuth();
  const isAdmin = currentUser?.role === 'ADMIN';

  const [employees, setEmployees] = useState([]);
  const [managers, setManagers] = useState([]);
  const [hrUsers, setHrUsers] = useState([]);
  const [searchQuery, setSearchQuery] = useState('');
  const [hrFilter, setHrFilter] = useState('');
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
    hr_id: '',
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
    hr_id: '',
    manager_id: '',
    employment_status: 'onboarding',
  });
  const [docNotes, setDocNotes] = useState({});
  const [verifyingDocId, setVerifyingDocId] = useState(null);
  const [hrAssignModal, setHrAssignModal] = useState(null);
  const [pendingHrConfirm, setPendingHrConfirm] = useState(null);

  const activeHrUsers = hrUsers.filter((h) => h.is_active);

  const formatHrLabel = useCallback(
    (hrIdVal, fallbackName = '', fallbackEmail = '') => {
      if (!hrIdVal) return 'Unassigned';
      const found = hrUsers.find((h) => h.id === hrIdVal);
      if (found) return `${found.full_name} (${found.email})`;
      if (fallbackName && fallbackName !== 'Unassigned') {
        return fallbackEmail ? `${fallbackName} (${fallbackEmail})` : fallbackName;
      }
      return hrIdVal;
    },
    [hrUsers]
  );

  const loadDirectory = useCallback(async () => {
    setLoading(true);
    try {
      const empParams = {};
      if (searchQuery.trim()) empParams.search = searchQuery.trim();
      if (isAdmin && hrFilter) empParams.hr_id = hrFilter;

      const requests = [
        apiClient.get('/employees', { params: empParams }),
        apiClient.get('/employees/managers'),
      ];
      if (isAdmin) {
        requests.push(apiClient.get('/admin/users', { params: { role: 'HR' } }));
      }
      const [empRes, mgrRes, hrRes] = await Promise.all(requests);
      setEmployees(empRes.data.employees || []);
      setManagers(mgrRes.data.managers || []);
      if (hrRes) {
        setHrUsers(hrRes.data.users || []);
      }
    } catch (err) {
      onError?.(extractErrorMessage(err, 'Failed to load employees.'));
    } finally {
      setLoading(false);
    }
  }, [searchQuery, hrFilter, isAdmin, onError]);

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
      if (isAdmin) {
        payload.hr_id = empForm.hr_id || null;
      }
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
        hr_id: '',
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
      hr_id: emp.hr_id || '',
      manager_id: emp.manager_id || '',
      employment_status: emp.employment_status || 'onboarding',
    });
  };

  const commitEmployeeUpdate = async (empId, payload, successMessage) => {
    onError?.('');
    onFeedback?.('');
    try {
      await apiClient.put(`/employees/${empId}`, payload);
      onFeedback?.(successMessage);
      setEditingEmployee(null);
      setHrAssignModal(null);
      await loadDirectory();
      await onDataChanged?.();
      if (selectedDetail?.employee?.id === empId) {
        await handleInspectEmployee(empId);
      }
    } catch (err) {
      onError?.(extractErrorMessage(err, 'Failed to update employee.'));
    }
  };

  const handleSaveEmployeeEdit = async (e) => {
    e.preventDefault();
    if (!editingEmployee) return;
    const payload = {
      ...editForm,
      manager_id: editForm.manager_id || '',
    };
    if (!isAdmin) {
      delete payload.hr_id;
    } else {
      payload.hr_id = editForm.hr_id || '';
      const prevHrId = editingEmployee.hr_id || '';
      if (payload.hr_id !== prevHrId) {
        setPendingHrConfirm({
          employee: editingEmployee,
          previousHrLabel: formatHrLabel(
            prevHrId,
            editingEmployee.hr_name,
            editingEmployee.hr_email
          ),
          newHrId: payload.hr_id,
          newHrLabel: formatHrLabel(payload.hr_id),
          payload,
          successMessage: `Updated "${editForm.full_name}" and HR ownership (${formatHrLabel(payload.hr_id)}).`,
        });
        return;
      }
    }
    await commitEmployeeUpdate(
      editingEmployee.id,
      payload,
      `Updated employee "${editForm.full_name}".`
    );
  };

  const openAssignHrModal = (emp) => {
    setHrAssignModal({
      employee: emp,
      targetHrId: emp.hr_id || '',
    });
  };

  const requestHrAssignmentConfirm = (e) => {
    e.preventDefault();
    if (!hrAssignModal) return;
    const { employee, targetHrId } = hrAssignModal;
    const prevHrId = employee.hr_id || '';
    if (targetHrId === prevHrId) {
      setHrAssignModal(null);
      return;
    }
    const previousHrLabel = formatHrLabel(prevHrId, employee.hr_name, employee.hr_email);
    const newHrLabel = formatHrLabel(targetHrId);
    setPendingHrConfirm({
      employee,
      previousHrLabel,
      newHrId: targetHrId,
      newHrLabel,
      payload: { hr_id: targetHrId },
      successMessage: targetHrId
        ? `Assigned "${employee.full_name}" to ${newHrLabel}.`
        : `Unassigned "${employee.full_name}" from ${previousHrLabel}.`,
    });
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
    if (verifyingDocId === docId) return;
    const note = (docNotes[docId] || '').trim();
    if (status === 'rejected' && !note) {
      onError?.('Please enter a rejection reason before rejecting a document.');
      return;
    }
    setVerifyingDocId(docId);
    onError?.('');
    onFeedback?.('');
    try {
      const { data } = await apiClient.put(`/documents/${docId}/verify`, {
        status,
        reason: note,
        review_notes: note,
      });
      const updatedDoc = data?.document;
      if (updatedDoc) {
        setSelectedDetail((prev) =>
          prev
            ? {
                ...prev,
                documents: (prev.documents || []).map((d) =>
                  d.id === docId ? { ...d, ...updatedDoc } : d
                ),
              }
            : prev
        );
      }
      setDocNotes((prev) => {
        const next = { ...prev };
        delete next[docId];
        return next;
      });
      onFeedback?.(`Document ${status}.`);
      await loadDirectory();
      await onDataChanged?.();
      if (selectedDetail?.employee?.id) {
        await handleInspectEmployee(selectedDetail.employee.id);
      }
    } catch (err) {
      onError?.(extractErrorMessage(err, 'Failed to verify document.'));
      if (err?.response?.status === 409 && selectedDetail?.employee?.id) {
        await handleInspectEmployee(selectedDetail.employee.id);
      }
    } finally {
      setVerifyingDocId(null);
    }
  };

  const handleDownloadDoc = async (doc) => {
    onError?.('');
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
      onError?.(await extractBlobErrorMessage(err, 'Could not download document.'));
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
            {isAdmin && (
              <div>
                <select
                  value={empForm.hr_id}
                  onChange={(e) => setEmpForm({ ...empForm, hr_id: e.target.value })}
                  aria-label="Assigned HR Representative"
                  className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm bg-white"
                >
                  <option value="">Assign HR Representative (Optional)</option>
                  {activeHrUsers.map((hr) => (
                    <option key={hr.id} value={hr.id}>
                      {hr.full_name} ({hr.email})
                    </option>
                  ))}
                </select>
                {activeHrUsers.length === 0 && (
                  <p className="text-[11px] text-amber-700 mt-1">
                    No active HR representatives exist yet. Employees created without one remain unassigned.
                  </p>
                )}
              </div>
            )}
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
            <div className="flex flex-wrap items-center gap-2 w-full sm:w-auto">
              {isAdmin && (
                <select
                  value={hrFilter}
                  onChange={(e) => setHrFilter(e.target.value)}
                  aria-label="Filter employees by HR representative"
                  className="px-3 py-1.5 rounded-lg border border-slate-300 text-xs bg-white"
                >
                  <option value="">All Employees</option>
                  <option value="unassigned">Unassigned Only</option>
                  {hrUsers.map((hr) => (
                    <option key={hr.id} value={hr.id}>
                      HR: {hr.full_name}{hr.is_active ? '' : ' (Inactive)'}
                    </option>
                  ))}
                </select>
              )}
              <div className="relative flex-1 sm:w-60">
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
          </div>

          {loading ? (
            <p className="text-xs text-slate-500 py-6 text-center">Loading employees...</p>
          ) : employees.length === 0 ? (
            <p className="text-xs text-slate-500 py-6 text-center">
              {!isAdmin && !searchQuery.trim()
                ? 'No employees are currently assigned to you.'
                : 'No matching employees found.'}
            </p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="border-b border-slate-200 text-slate-500">
                    <th className="pb-2.5 font-medium">Employee</th>
                    <th className="pb-2.5 font-medium">Dept &amp; Designation</th>
                    <th className="pb-2.5 font-medium">Joining &amp; Manager</th>
                    <th className="pb-2.5 font-medium">Assigned HR</th>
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
                      <td className="py-3">
                        {emp.hr_id ? (
                          <div>
                            <p className="font-medium text-slate-800">{emp.hr_name || 'Assigned'}</p>
                            {emp.hr_email && <p className="text-[11px] text-slate-400">{emp.hr_email}</p>}
                          </div>
                        ) : (
                          <span className="inline-flex items-center px-2 py-0.5 rounded-full text-[11px] font-medium bg-amber-50 text-amber-700 border border-amber-200">
                            Unassigned
                          </span>
                        )}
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
                        {isAdmin && (
                          <button
                            type="button"
                            onClick={() => openAssignHrModal(emp)}
                            className="inline-flex items-center gap-1 px-2 py-1 rounded border border-emerald-200 text-emerald-700 text-[11px] font-medium hover:bg-emerald-50"
                          >
                            <UserCheck className="w-3 h-3" /> {emp.hr_id ? 'Reassign HR' : 'Assign HR'}
                          </button>
                        )}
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
            {isAdmin && (
              <select
                value={editForm.hr_id}
                onChange={(e) => setEditForm({ ...editForm, hr_id: e.target.value })}
                aria-label="Edit Assigned HR"
                className="px-3 py-2 rounded-lg border border-slate-300 text-sm bg-white"
              >
                <option value="">Unassigned HR</option>
                {activeHrUsers.map((hr) => (
                  <option key={hr.id} value={hr.id}>
                    HR: {hr.full_name}
                  </option>
                ))}
              </select>
            )}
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
        <EmployeeDetailPanel
          detail={selectedDetail}
          isAdmin={isAdmin}
          onClose={() => setSelectedDetail(null)}
          onAssignHr={openAssignHrModal}
          onUpdateTaskStatus={handleUpdateTaskStatus}
          docNotes={docNotes}
          onDocNoteChange={(id, val) => setDocNotes((prev) => ({ ...prev, [id]: val }))}
          onDownloadDoc={handleDownloadDoc}
          onVerifyDocument={handleVerifyDocument}
          verifyingDocId={verifyingDocId}
        />
      )}

      {isAdmin && hrAssignModal && (
        <div
          className="fixed inset-0 z-40 flex items-center justify-center bg-slate-900/50 p-4"
          role="dialog"
          aria-modal="true"
          aria-labelledby="assign-hr-modal-title"
        >
          <div className="w-full max-w-md rounded-xl bg-white border border-slate-200 shadow-xl p-5">
            <div className="flex items-start justify-between gap-3 pb-3 border-b border-slate-100">
              <div className="flex items-center gap-2.5">
                <div className="w-9 h-9 rounded-lg bg-indigo-50 text-indigo-600 flex items-center justify-center shrink-0">
                  <UserCheck className="w-5 h-5" />
                </div>
                <div>
                  <h3 id="assign-hr-modal-title" className="text-sm font-bold text-slate-900">
                    {hrAssignModal.employee.hr_id ? 'Reassign HR Representative' : 'Assign HR Representative'}
                  </h3>
                  <p className="text-xs text-slate-500">
                    {hrAssignModal.employee.full_name} ({hrAssignModal.employee.email})
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setHrAssignModal(null)}
                className="p-1 text-slate-400 hover:text-slate-600"
                aria-label="Close HR assignment dialog"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <form onSubmit={requestHrAssignmentConfirm} className="mt-4 space-y-3 text-xs">
              <div className="p-2.5 rounded-lg bg-slate-50 border border-slate-200">
                <p className="text-[11px] text-slate-500">Current HR Representative</p>
                <p className="font-semibold text-slate-800 mt-0.5">
                  {formatHrLabel(
                    hrAssignModal.employee.hr_id || '',
                    hrAssignModal.employee.hr_name,
                    hrAssignModal.employee.hr_email
                  )}
                </p>
              </div>

              <div>
                <label className="block font-medium text-slate-700 mb-1">
                  New HR Assignment
                </label>
                <select
                  value={hrAssignModal.targetHrId}
                  onChange={(e) =>
                    setHrAssignModal({ ...hrAssignModal, targetHrId: e.target.value })
                  }
                  className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm bg-white"
                >
                  <option value="">Unassigned (No HR Owner)</option>
                  {activeHrUsers.map((hr) => (
                    <option key={hr.id} value={hr.id}>
                      {hr.full_name} ({hr.email})
                    </option>
                  ))}
                </select>
                {activeHrUsers.length === 0 && (
                  <p className="text-[11px] text-amber-700 mt-1">
                    No active HR representatives exist. Create or activate an HR user in User Accounts.
                  </p>
                )}
              </div>

              <div className="pt-3 border-t border-slate-100 flex items-center justify-end gap-2">
                <button
                  type="button"
                  onClick={() => setHrAssignModal(null)}
                  className="px-3.5 py-2 rounded-lg border border-slate-300 text-xs font-medium text-slate-700 hover:bg-slate-50"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={hrAssignModal.targetHrId === (hrAssignModal.employee.hr_id || '')}
                  className="px-4 py-2 rounded-lg bg-indigo-600 hover:bg-indigo-700 disabled:opacity-50 text-white text-xs font-semibold"
                >
                  Continue
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      <ConfirmDialog
        open={Boolean(pendingHrConfirm)}
        title={
          !pendingHrConfirm?.newHrId
            ? 'Confirm HR Unassignment'
            : pendingHrConfirm?.employee?.hr_id
              ? 'Confirm HR Reassignment'
              : 'Confirm HR Assignment'
        }
        message={
          pendingHrConfirm
            ? `Change HR owner for ${pendingHrConfirm.employee.full_name} from "${pendingHrConfirm.previousHrLabel}" to "${pendingHrConfirm.newHrLabel}"? Access, notifications, and dashboard analytics will update immediately.`
            : ''
        }
        confirmLabel={pendingHrConfirm?.newHrId ? 'Confirm Assignment' : 'Unassign HR'}
        tone={pendingHrConfirm?.newHrId ? 'primary' : 'danger'}
        onCancel={() => setPendingHrConfirm(null)}
        onConfirm={async () => {
          const item = pendingHrConfirm;
          setPendingHrConfirm(null);
          if (item) {
            await commitEmployeeUpdate(
              item.employee.id,
              item.payload,
              item.successMessage
            );
          }
        }}
      />
    </div>
  );
}
