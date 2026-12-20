import { useEffect, useState } from 'react';
import { CheckCircle2, Landmark, Lock } from 'lucide-react';
import apiClient, { extractErrorMessage } from '../api/client';
import StatusBadge from './StatusBadge';

export default function BankDetailsFormPanel({ employee, task, bankDocuments = [], onSaved, onError, onFeedback }) {
  const savedBank = employee?.bank_details || null;
  const [form, setForm] = useState({
    account_holder_name: '',
    bank_name: '',
    account_number: '',
    confirm_account_number: '',
    ifsc_code: '',
    account_type: 'savings',
    branch_name: '',
    submission_notes: '',
  });
  const [chequeFile, setChequeFile] = useState(null);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    setForm({
      account_holder_name: savedBank?.account_holder_name || employee?.full_name || '',
      bank_name: savedBank?.bank_name || employee?.bank_name || '',
      account_number: '',
      confirm_account_number: '',
      ifsc_code: savedBank?.ifsc_code || '',
      account_type: savedBank?.account_type || 'savings',
      branch_name: savedBank?.branch_name || '',
      submission_notes: task?.submission_notes || '',
    });
  }, [employee, savedBank, task]);

  const mismatch =
    form.account_number &&
    form.confirm_account_number &&
    form.account_number.trim() !== form.confirm_account_number.trim();

  const handleSubmit = async (e) => {
    e.preventDefault();
    onError?.('');
    onFeedback?.('');
    if (form.account_number.trim() !== form.confirm_account_number.trim()) {
      onError?.('Account number and Confirm account number do not match.');
      return;
    }

    setSaving(true);
    try {
      const payload = {
        account_holder_name: form.account_holder_name.trim(),
        bank_name: form.bank_name.trim(),
        account_number: form.account_number.trim(),
        confirm_account_number: form.confirm_account_number.trim(),
        ifsc_code: form.ifsc_code.trim().toUpperCase(),
        account_type: form.account_type,
        branch_name: form.branch_name.trim(),
        submission_notes: form.submission_notes.trim(),
      };
      await apiClient.put('/employees/me/bank-details', payload);

      if (chequeFile) {
        const fd = new FormData();
        fd.append('title', `${payload.bank_name} Cancelled Cheque / Passbook`);
        fd.append('doc_type', 'Bank Details');
        if (payload.submission_notes) {
          fd.append('submission_notes', payload.submission_notes);
        }
        fd.append('file', chequeFile);
        await apiClient.post('/documents/upload', fd);
      }

      setForm((prev) => ({ ...prev, account_number: '', confirm_account_number: '' }));
      setChequeFile(null);
      onFeedback?.(
        chequeFile
          ? 'Bank details saved securely and cancelled cheque/passbook uploaded for HR verification.'
          : 'Payroll bank details saved securely and masked on your profile.'
      );
      await onSaved?.();
    } catch (err) {
      onError?.(extractErrorMessage(err, 'Failed to submit bank details.'));
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-sm space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Landmark className="w-4 h-4 text-indigo-600" />
          <h3 className="text-sm font-semibold text-slate-900">Payroll Bank Details</h3>
        </div>
        {task && <StatusBadge value={task.status} />}
      </div>

      {savedBank && (
        <div className="rounded-lg border border-emerald-200 bg-emerald-50/50 p-3 text-xs space-y-1">
          <div className="flex items-center justify-between gap-2">
            <span className="font-semibold text-emerald-900 flex items-center gap-1">
              <Lock className="w-3.5 h-3.5" /> Saved Bank Account (Masked)
            </span>
            <span className="font-mono font-bold text-emerald-800">
              {savedBank.account_number_masked || `XXXX${employee.bank_account_last4}`}
            </span>
          </div>
          <p className="text-emerald-800">
            {savedBank.account_holder_name} · {savedBank.bank_name} ({savedBank.account_type}) · IFSC:{' '}
            <span className="font-mono">{savedBank.ifsc_code}</span> · Branch: {savedBank.branch_name}
          </p>
        </div>
      )}

      {bankDocuments.length > 0 && (
        <div className="space-y-2">
          <p className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">
            Uploaded Bank Proof Documents ({bankDocuments.length})
          </p>
          {bankDocuments.map((d) => (
            <div
              key={d.id}
              className="p-2.5 rounded-lg border border-slate-200 flex items-center justify-between gap-2 text-xs"
            >
              <div>
                <p className="font-medium text-slate-800">{d.title}</p>
                <p className="text-[11px] text-slate-500">{d.file_name}</p>
                {(d.rejection_reason || d.review_notes) && (
                  <p className="text-[11px] text-rose-700 mt-0.5">
                    HR Note: {d.rejection_reason || d.review_notes}
                  </p>
                )}
              </div>
              <StatusBadge value={d.status} />
            </div>
          ))}
        </div>
      )}

      <form onSubmit={handleSubmit} className="space-y-3 text-xs">
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          <div>
            <label className="block font-medium text-slate-600 mb-1">Account Holder Name *</label>
            <input
              type="text"
              required
              value={form.account_holder_name}
              onChange={(e) => setForm({ ...form, account_holder_name: e.target.value })}
              className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
            />
          </div>
          <div>
            <label className="block font-medium text-slate-600 mb-1">Bank Name *</label>
            <input
              type="text"
              required
              placeholder="e.g. HDFC Bank / Chase"
              value={form.bank_name}
              onChange={(e) => setForm({ ...form, bank_name: e.target.value })}
              className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
            />
          </div>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          <div>
            <label className="block font-medium text-slate-600 mb-1">Account Number *</label>
            <input
              type="password"
              required
              autoComplete="off"
              placeholder={savedBank ? 'Enter full account number to update' : '6-24 digit account number'}
              value={form.account_number}
              onChange={(e) => setForm({ ...form, account_number: e.target.value })}
              className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
            />
          </div>
          <div>
            <label className="block font-medium text-slate-600 mb-1">Confirm Account Number *</label>
            <input
              type="password"
              required
              autoComplete="off"
              placeholder="Re-enter account number"
              value={form.confirm_account_number}
              onChange={(e) => setForm({ ...form, confirm_account_number: e.target.value })}
              className={`w-full px-3 py-2 rounded-lg border text-sm ${
                mismatch ? 'border-rose-400 bg-rose-50/40' : 'border-slate-300'
              }`}
            />
            {mismatch && (
              <p className="text-[11px] text-rose-600 mt-0.5">Account numbers do not match.</p>
            )}
          </div>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
          <div>
            <label className="block font-medium text-slate-600 mb-1">IFSC Code *</label>
            <input
              type="text"
              required
              placeholder="HDFC0001234"
              value={form.ifsc_code}
              onChange={(e) => setForm({ ...form, ifsc_code: e.target.value.toUpperCase() })}
              className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm font-mono uppercase"
            />
          </div>
          <div>
            <label className="block font-medium text-slate-600 mb-1">Account Type *</label>
            <select
              value={form.account_type}
              onChange={(e) => setForm({ ...form, account_type: e.target.value })}
              className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm bg-white"
            >
              <option value="savings">Savings</option>
              <option value="salary">Salary</option>
              <option value="current">Current</option>
            </select>
          </div>
          <div>
            <label className="block font-medium text-slate-600 mb-1">Branch Name *</label>
            <input
              type="text"
              required
              placeholder="e.g. Indiranagar"
              value={form.branch_name}
              onChange={(e) => setForm({ ...form, branch_name: e.target.value })}
              className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
            />
          </div>
        </div>

        <div>
          <label className="block font-medium text-slate-600 mb-1">
            Cancelled Cheque or Bank Passbook (Optional · PDF/PNG/JPG)
          </label>
          <input
            type="file"
            accept=".pdf,.png,.jpg,.jpeg"
            onChange={(e) => setChequeFile(e.target.files?.[0] || null)}
            className="w-full text-xs text-slate-600"
          />
        </div>

        <div>
          <label className="block font-medium text-slate-600 mb-1">
            Submission Note (Optional — visible to HR)
          </label>
          <input
            type="text"
            placeholder="Optional payroll note for HR"
            value={form.submission_notes}
            onChange={(e) => setForm({ ...form, submission_notes: e.target.value })}
            className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
          />
        </div>

        <button
          type="submit"
          disabled={saving || Boolean(mismatch)}
          className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-indigo-600 hover:bg-indigo-700 disabled:opacity-60 text-white text-xs font-semibold"
        >
          <CheckCircle2 className="w-3.5 h-3.5" />
          {saving ? 'Submitting...' : savedBank ? 'Update Bank Details' : 'Submit Bank Details'}
        </button>
      </form>
    </div>
  );
}
