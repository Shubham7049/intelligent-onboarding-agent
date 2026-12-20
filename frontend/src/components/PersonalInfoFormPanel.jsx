import { useEffect, useState } from 'react';
import { CheckCircle2, UserCheck } from 'lucide-react';
import apiClient, { extractErrorMessage } from '../api/client';
import StatusBadge from './StatusBadge';

export default function PersonalInfoFormPanel({ employee, task, onSaved, onError, onFeedback }) {
  const [form, setForm] = useState({
    full_name: '',
    personal_email: '',
    phone: '',
    date_of_birth: '',
    location: '',
    current_address: '',
    permanent_address: '',
    emergency_contact_name: '',
    emergency_contact_relationship: '',
    emergency_contact_phone: '',
    submission_notes: '',
  });
  const [sameAsCurrent, setSameAsCurrent] = useState(false);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (!employee) return;
    const curAddr = employee.current_address || employee.address || '';
    const permAddr = employee.permanent_address || '';
    setForm({
      full_name: employee.full_name || '',
      personal_email: employee.personal_email || '',
      phone: employee.phone || '',
      date_of_birth: employee.date_of_birth || '',
      location: employee.location || '',
      current_address: curAddr,
      permanent_address: permAddr,
      emergency_contact_name: employee.emergency_contact_name || '',
      emergency_contact_relationship: employee.emergency_contact_relationship || '',
      emergency_contact_phone: employee.emergency_contact_phone || employee.emergency_contact || '',
      submission_notes: task?.submission_notes || '',
    });
    setSameAsCurrent(Boolean(curAddr && permAddr && curAddr === permAddr));
  }, [employee, task]);

  const handleCurrentAddrChange = (val) => {
    setForm((prev) => ({
      ...prev,
      current_address: val,
      permanent_address: sameAsCurrent ? val : prev.permanent_address,
    }));
  };

  const handleSameToggle = (checked) => {
    setSameAsCurrent(checked);
    if (checked) {
      setForm((prev) => ({ ...prev, permanent_address: prev.current_address }));
    }
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    setSaving(true);
    onError?.('');
    onFeedback?.('');
    try {
      const payload = {
        full_name: form.full_name.trim(),
        personal_email: form.personal_email.trim(),
        phone: form.phone.trim(),
        date_of_birth: form.date_of_birth.trim(),
        location: form.location.trim(),
        current_address: form.current_address.trim(),
        permanent_address: (sameAsCurrent ? form.current_address : form.permanent_address).trim(),
        emergency_contact_name: form.emergency_contact_name.trim(),
        emergency_contact_relationship: form.emergency_contact_relationship.trim(),
        emergency_contact_phone: form.emergency_contact_phone.trim(),
        submission_notes: form.submission_notes.trim(),
      };
      const { data } = await apiClient.put('/employees/me/personal-info', payload);
      const taskDone = data?.task?.status === 'completed';
      onFeedback?.(
        taskDone
          ? 'Personal information saved and Complete Personal Information task marked completed.'
          : 'Personal information draft saved.'
      );
      await onSaved?.();
    } catch (err) {
      onError?.(extractErrorMessage(err, 'Failed to save personal information.'));
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-sm">
      <div className="flex flex-wrap items-center justify-between gap-2 mb-4">
        <div className="flex items-center gap-2">
          <UserCheck className="w-4 h-4 text-indigo-600" />
          <h3 className="text-sm font-semibold text-slate-900">Complete Personal Information</h3>
        </div>
        {task && <StatusBadge value={task.status} />}
      </div>

      <form onSubmit={handleSubmit} className="space-y-3 text-xs">
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          <div>
            <label className="block font-medium text-slate-600 mb-1">Full Name *</label>
            <input
              type="text"
              required
              value={form.full_name}
              onChange={(e) => setForm({ ...form, full_name: e.target.value })}
              className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
            />
          </div>
          <div>
            <label className="block font-medium text-slate-600 mb-1">Personal Email *</label>
            <input
              type="email"
              required
              placeholder="name@personal.com"
              value={form.personal_email}
              onChange={(e) => setForm({ ...form, personal_email: e.target.value })}
              className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
            />
          </div>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
          <div>
            <label className="block font-medium text-slate-600 mb-1">Phone Number *</label>
            <input
              type="text"
              required
              placeholder="+91-9876543210"
              value={form.phone}
              onChange={(e) => setForm({ ...form, phone: e.target.value })}
              className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
            />
          </div>
          <div>
            <label className="block font-medium text-slate-600 mb-1">Date of Birth *</label>
            <input
              type="date"
              required
              value={form.date_of_birth}
              onChange={(e) => setForm({ ...form, date_of_birth: e.target.value })}
              className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
            />
          </div>
          <div>
            <label className="block font-medium text-slate-600 mb-1">Work Location</label>
            <input
              type="text"
              value={form.location}
              onChange={(e) => setForm({ ...form, location: e.target.value })}
              className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
            />
          </div>
        </div>

        <div>
          <label className="block font-medium text-slate-600 mb-1">Current Residential Address *</label>
          <input
            type="text"
            required
            placeholder="Flat/Street, City, State, PIN/ZIP"
            value={form.current_address}
            onChange={(e) => handleCurrentAddrChange(e.target.value)}
            className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
          />
        </div>

        <div>
          <div className="flex items-center justify-between mb-1">
            <label className="block font-medium text-slate-600">Permanent Address *</label>
            <label className="inline-flex items-center gap-1.5 text-[11px] text-slate-600 cursor-pointer">
              <input
                type="checkbox"
                checked={sameAsCurrent}
                onChange={(e) => handleSameToggle(e.target.checked)}
                className="rounded border-slate-300 text-indigo-600"
              />
              Same as current address
            </label>
          </div>
          <input
            type="text"
            required
            disabled={sameAsCurrent}
            placeholder="Permanent Street, City, State, PIN/ZIP"
            value={sameAsCurrent ? form.current_address : form.permanent_address}
            onChange={(e) => setForm({ ...form, permanent_address: e.target.value })}
            className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm disabled:bg-slate-50"
          />
        </div>

        <div className="pt-2 border-t border-slate-100">
          <p className="font-semibold text-slate-700 mb-2">Emergency Contact Details</p>
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
            <div>
              <label className="block font-medium text-slate-600 mb-1">Contact Name *</label>
              <input
                type="text"
                required
                placeholder="e.g. Rajesh Kapoor"
                value={form.emergency_contact_name}
                onChange={(e) => setForm({ ...form, emergency_contact_name: e.target.value })}
                className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
              />
            </div>
            <div>
              <label className="block font-medium text-slate-600 mb-1">Relationship *</label>
              <input
                type="text"
                required
                placeholder="e.g. Parent / Spouse"
                value={form.emergency_contact_relationship}
                onChange={(e) =>
                  setForm({ ...form, emergency_contact_relationship: e.target.value })
                }
                className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
              />
            </div>
            <div>
              <label className="block font-medium text-slate-600 mb-1">Emergency Phone *</label>
              <input
                type="text"
                required
                placeholder="+91-9988776655"
                value={form.emergency_contact_phone}
                onChange={(e) => setForm({ ...form, emergency_contact_phone: e.target.value })}
                className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
              />
            </div>
          </div>
        </div>

        <div>
          <label className="block font-medium text-slate-600 mb-1">
            Submission Note (Optional — visible to HR)
          </label>
          <input
            type="text"
            placeholder="Any clarification about your personal details or address"
            value={form.submission_notes}
            onChange={(e) => setForm({ ...form, submission_notes: e.target.value })}
            className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
          />
        </div>

        <button
          type="submit"
          disabled={saving}
          className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-indigo-600 hover:bg-indigo-700 disabled:opacity-60 text-white text-xs font-semibold"
        >
          <CheckCircle2 className="w-3.5 h-3.5" />
          {saving ? 'Submitting...' : 'Save & Submit Personal Info'}
        </button>
      </form>
    </div>
  );
}
