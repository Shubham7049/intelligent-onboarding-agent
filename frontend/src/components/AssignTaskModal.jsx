import { useEffect, useState } from 'react';
import { ClipboardPlus, Sparkles, X } from 'lucide-react';
import apiClient, { extractErrorMessage } from '../api/client';

const CATEGORY_OPTIONS = [
  'Technical Training',
  'Team Orientation',
  'IT Setup',
  'Project Familiarization',
  'Compliance',
  'Other',
];

const QUICK_TEMPLATES = [
  {
    label: 'Development Environment Setup',
    title: 'Development Environment Setup',
    category: 'IT Setup',
    priority: 'high',
    description:
      'Install VS Code and required development tools, configure Git and GitHub SSH access, and review the team development workflow.',
  },
  {
    label: 'Team Orientation',
    title: 'Team Orientation',
    category: 'Team Orientation',
    priority: 'high',
    description:
      'Attend the team introduction session, understand team responsibilities, and learn daily communication and collaboration practices.',
  },
  {
    label: 'Project Familiarization',
    title: 'Project Familiarization',
    category: 'Project Familiarization',
    priority: 'medium',
    description:
      'Review existing project documentation, understand system architecture, and learn the core technologies used by the team.',
  },
  {
    label: 'Technical Training',
    title: 'Technical Training',
    category: 'Technical Training',
    priority: 'medium',
    description:
      'Complete the assigned technical learning material, understand team coding standards, and complete the introductory technical assessment.',
  },
];

function defaultDueDate() {
  const dt = new Date();
  dt.setDate(dt.getDate() + 5);
  return dt.toISOString().slice(0, 10);
}

export default function AssignTaskModal({ open, employee, onClose, onAssigned }) {
  const [title, setTitle] = useState('');
  const [description, setDescription] = useState('');
  const [category, setCategory] = useState('IT Setup');
  const [priority, setPriority] = useState('medium');
  const [dueDate, setDueDate] = useState(defaultDueDate);
  const [submitting, setSubmitting] = useState(false);
  const [formError, setFormError] = useState('');

  useEffect(() => {
    if (!open) return undefined;
    setTitle('');
    setDescription('');
    setCategory('IT Setup');
    setPriority('medium');
    setDueDate(defaultDueDate());
    setFormError('');
    const handleKey = (e) => {
      if (e.key === 'Escape' && !submitting) onClose?.();
    };
    window.addEventListener('keydown', handleKey);
    return () => window.removeEventListener('keydown', handleKey);
  }, [open, employee?.id, submitting, onClose]);

  if (!open || !employee) return null;

  const applyTemplate = (tpl) => {
    setTitle(tpl.title);
    setDescription(tpl.description);
    setCategory(tpl.category);
    setPriority(tpl.priority);
    setFormError('');
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (title.trim().length < 2) {
      setFormError('Task title must be at least 2 characters.');
      return;
    }
    if (!dueDate) {
      setFormError('Please select a due date.');
      return;
    }
    setSubmitting(true);
    setFormError('');
    try {
      const { data } = await apiClient.post(`/onboarding/${employee.id}/tasks`, {
        employee_id: employee.id,
        title: title.trim(),
        description: description.trim(),
        category,
        priority,
        due_date: dueDate,
      });
      await onAssigned?.(data.task);
      onClose?.();
    } catch (err) {
      setFormError(extractErrorMessage(err, 'Failed to assign custom onboarding task.'));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4"
      role="dialog"
      aria-modal="true"
      aria-labelledby="assign-task-modal-title"
    >
      <div className="w-full max-w-lg rounded-xl bg-white border border-slate-200 shadow-xl p-5 max-h-[92vh] overflow-y-auto">
        <div className="flex items-start justify-between gap-3 pb-3 border-b border-slate-100">
          <div className="flex items-center gap-2.5">
            <div className="w-9 h-9 rounded-lg bg-indigo-50 text-indigo-600 flex items-center justify-center shrink-0">
              <ClipboardPlus className="w-5 h-5" />
            </div>
            <div>
              <h3 id="assign-task-modal-title" className="text-sm font-bold text-slate-900">
                Assign Custom Onboarding Task
              </h3>
              <p className="text-xs text-slate-500">
                Assign a role-specific onboarding task to {employee.full_name}
              </p>
            </div>
          </div>
          <button
            type="button"
            disabled={submitting}
            onClick={onClose}
            className="p-1 text-slate-400 hover:text-slate-600"
            aria-label="Close assign task dialog"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="mt-3">
          <p className="text-[11px] font-medium text-slate-500 mb-1.5 flex items-center gap-1">
            <Sparkles className="w-3 h-3 text-indigo-600" /> Quick Onboarding Templates
          </p>
          <div className="flex flex-wrap gap-1.5">
            {QUICK_TEMPLATES.map((tpl) => (
              <button
                key={tpl.label}
                type="button"
                onClick={() => applyTemplate(tpl)}
                className="px-2.5 py-1 rounded-md border border-indigo-200 bg-indigo-50/50 hover:bg-indigo-100 text-[11px] font-medium text-indigo-700"
              >
                {tpl.label}
              </button>
            ))}
          </div>
        </div>

        {formError && (
          <div className="mt-3 rounded-lg bg-rose-50 border border-rose-200 px-3 py-2 text-xs text-rose-700">
            {formError}
          </div>
        )}

        <form onSubmit={handleSubmit} className="mt-4 space-y-3 text-xs">
          <div>
            <label className="block font-medium text-slate-600 mb-1">Assigned Employee</label>
            <input
              type="text"
              readOnly
              value={`${employee.full_name} — ${employee.department || 'Team Member'}`}
              className="w-full px-3 py-2 rounded-lg border border-slate-200 bg-slate-50 text-slate-700 text-sm"
            />
          </div>

          <div>
            <label className="block font-medium text-slate-600 mb-1">Task Title *</label>
            <input
              type="text"
              required
              placeholder="e.g. Development Environment Setup"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
            />
          </div>

          <div>
            <label className="block font-medium text-slate-600 mb-1">
              Instructions / Description
            </label>
            <textarea
              rows={3}
              placeholder="Describe the onboarding steps, links, or expectations for this employee..."
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
            />
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
            <div>
              <label className="block font-medium text-slate-600 mb-1">Category *</label>
              <select
                value={category}
                onChange={(e) => setCategory(e.target.value)}
                className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm bg-white"
              >
                {CATEGORY_OPTIONS.map((cat) => (
                  <option key={cat} value={cat}>
                    {cat}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="block font-medium text-slate-600 mb-1">Priority *</label>
              <select
                value={priority}
                onChange={(e) => setPriority(e.target.value)}
                className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm bg-white"
              >
                <option value="low">Low</option>
                <option value="medium">Medium</option>
                <option value="high">High</option>
              </select>
            </div>
            <div>
              <label className="block font-medium text-slate-600 mb-1">Due Date *</label>
              <input
                type="date"
                required
                value={dueDate}
                onChange={(e) => setDueDate(e.target.value)}
                className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
              />
            </div>
          </div>

          <div className="pt-3 border-t border-slate-100 flex items-center justify-end gap-2">
            <button
              type="button"
              disabled={submitting}
              onClick={onClose}
              className="px-3.5 py-2 rounded-lg border border-slate-300 text-xs font-medium text-slate-700 hover:bg-slate-50"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={submitting}
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-indigo-600 hover:bg-indigo-700 disabled:opacity-60 text-white text-xs font-semibold"
            >
              <ClipboardPlus className="w-3.5 h-3.5" />
              {submitting ? 'Assigning...' : 'Assign Task'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
