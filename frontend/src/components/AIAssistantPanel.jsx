import { useCallback, useEffect, useState } from 'react';
import {
  AlertCircle,
  Bot,
  Loader2,
  MessageSquarePlus,
  Send,
  Sparkles,
  Trash2,
} from 'lucide-react';
import apiClient, { extractErrorMessage } from '../api/client';
import { useAuth } from '../context/AuthContext';
import ConfirmDialog from './ConfirmDialog';

const ROLE_PROMPTS = {
  EMPLOYEE: [
    'What is my onboarding status?',
    'Which tasks are pending?',
    'Has my identity document been approved?',
    'What documents do I need to upload?',
    'What should I complete before joining?',
  ],
  HR: [
    'How many employees are onboarding?',
    'Which employees have pending documents?',
    'Which employees have incomplete tasks?',
    'Show me employees with overdue onboarding activities.',
  ],
  MANAGER: [
    "How is my team's onboarding progressing?",
    'Which assigned employees have pending tasks?',
    'Which employees have upcoming joining dates?',
  ],
  ADMIN: [
    'How many active users are there?',
    'How many HR and manager accounts exist?',
    'Show system-level user statistics.',
  ],
};

const ROLE_PENDING_ACTIVITIES = {
  EMPLOYEE: 'Checking your onboarding information...',
  HR: 'Checking organization onboarding records...',
  MANAGER: 'Checking team onboarding progress...',
  ADMIN: 'Fetching system statistics...',
};

export default function AIAssistantPanel() {
  const { user } = useAuth();
  const role = user?.role || 'EMPLOYEE';
  const prompts = ROLE_PROMPTS[role] || ROLE_PROMPTS.EMPLOYEE;

  const [statusInfo, setStatusInfo] = useState(null);
  const [conversations, setConversations] = useState([]);
  const [conversationId, setConversationId] = useState(null);
  const [messages, setMessages] = useState([]);
  const [chatInput, setChatInput] = useState('');
  const [sending, setSending] = useState(false);
  const [loadingConvos, setLoadingConvos] = useState(true);
  const [error, setError] = useState('');
  const [confirmClear, setConfirmClear] = useState(false);

  const loadConversations = useCallback(async (selectLatest = false) => {
    setLoadingConvos(true);
    try {
      const [statRes, convRes] = await Promise.all([
        apiClient.get('/agent/status'),
        apiClient.get('/agent/conversations'),
      ]);
      setStatusInfo(statRes.data);
      const list = convRes.data.conversations || [];
      setConversations(list);
      if (selectLatest && list.length > 0) {
        const latest = list[0];
        setConversationId(latest.id);
        setMessages(latest.messages || []);
      }
    } catch (err) {
      setError(extractErrorMessage(err, 'Failed to load AI assistant status.'));
    } finally {
      setLoadingConvos(false);
    }
  }, []);

  useEffect(() => {
    loadConversations(true);
  }, [loadConversations]);

  const handleSelectConversation = async (id) => {
    if (!id) {
      setConversationId(null);
      setMessages([]);
      return;
    }
    setError('');
    try {
      const { data } = await apiClient.get(`/agent/conversations/${id}`);
      const convo = data.conversation;
      setConversationId(convo.id);
      setMessages(convo.messages || []);
    } catch (err) {
      setError(extractErrorMessage(err, 'Could not load conversation history.'));
    }
  };

  const handleClearConversation = async () => {
    setError('');
    if (!conversationId) {
      setMessages([]);
      return;
    }
    try {
      await apiClient.delete(`/agent/conversations/${conversationId}`);
      setConversationId(null);
      setMessages([]);
      await loadConversations(false);
    } catch (err) {
      setError(extractErrorMessage(err, 'Could not clear conversation.'));
    }
  };

  const handleSend = async (overrideText) => {
    const text = (overrideText ?? chatInput).trim();
    if (!text || sending) return;
    setError('');
    setSending(true);
    if (!overrideText) setChatInput('');

    setMessages((prev) => [
      ...prev,
      { role: 'user', content: text, timestamp: new Date().toISOString() },
    ]);

    try {
      const { data } = await apiClient.post('/agent/chat', {
        message: text,
        conversation_id: conversationId,
      });
      setConversationId(data.conversation_id);
      setMessages((prev) => [
        ...prev,
        {
          role: 'assistant',
          content: data.reply,
          activities: data.activities || [],
          sources: data.sources || [],
          timestamp: new Date().toISOString(),
        },
      ]);
      await loadConversations(false);
    } catch (err) {
      setError(extractErrorMessage(err, 'Failed to get a response from the onboarding assistant.'));
    } finally {
      setSending(false);
    }
  };

  return (
    <div className="bg-white rounded-xl border border-slate-200 shadow-sm flex flex-col h-[72vh]">
      <div className="px-5 py-3.5 border-b border-slate-200 flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2.5">
          <div className="w-8 h-8 rounded-lg bg-indigo-50 text-indigo-600 flex items-center justify-center">
            <Sparkles className="w-4 h-4" />
          </div>
          <div>
            <h2 className="text-sm font-semibold text-slate-900">
              AI Onboarding Assistant (LangGraph + Groq)
            </h2>
            <p className="text-[11px] text-slate-500">
              {statusInfo?.groq_configured
                ? `Active (${statusInfo.groq_model}) · Role: ${role}`
                : `Backend LLM key not configured — authorized tool fallback active · Role: ${role}`}
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {conversations.length > 0 && (
            <select
              value={conversationId || ''}
              onChange={(e) => handleSelectConversation(e.target.value)}
              className="px-2.5 py-1.5 rounded-lg border border-slate-300 text-xs bg-white max-w-[190px]"
              aria-label="Conversation history"
            >
              <option value="">New Conversation</option>
              {conversations.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.title || 'Conversation'}
                </option>
              ))}
            </select>
          )}
          <button
            type="button"
            onClick={() => {
              setConversationId(null);
              setMessages([]);
              setError('');
            }}
            className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-slate-300 text-xs font-medium text-slate-700 hover:bg-slate-50"
          >
            <MessageSquarePlus className="w-3.5 h-3.5" /> New
          </button>
          <button
            type="button"
            onClick={() => setConfirmClear(true)}
            disabled={messages.length === 0 && !conversationId}
            className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-rose-200 text-xs font-medium text-rose-700 hover:bg-rose-50 disabled:opacity-40"
          >
            <Trash2 className="w-3.5 h-3.5" /> Clear
          </button>
        </div>
      </div>

      {error && (
        <div className="mx-5 mt-3 rounded-lg bg-rose-50 border border-rose-200 px-3.5 py-2.5 text-xs text-rose-700 flex items-center gap-2">
          <AlertCircle className="w-4 h-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      <div className="flex-1 overflow-y-auto p-5 space-y-4">
        {loadingConvos && messages.length === 0 ? (
          <div className="flex items-center justify-center py-12 text-xs text-slate-500 gap-2">
            <Loader2 className="w-4 h-4 animate-spin text-indigo-600" />
            <span>Loading conversation history...</span>
          </div>
        ) : messages.length === 0 ? (
          <div className="text-center py-8">
            <div className="mx-auto w-10 h-10 rounded-full bg-indigo-50 text-indigo-600 flex items-center justify-center mb-3">
              <Bot className="w-5 h-5" />
            </div>
            <p className="text-sm font-medium text-slate-700">
              Ask about onboarding status, tasks, documents, or team progress.
            </p>
            <div className="mt-4 flex flex-wrap justify-center gap-2">
              {prompts.map((prompt) => (
                <button
                  key={prompt}
                  type="button"
                  onClick={() => handleSend(prompt)}
                  className="px-3 py-1.5 rounded-full border border-slate-200 text-xs text-slate-700 hover:border-indigo-300 hover:bg-indigo-50/40 transition-colors"
                >
                  {prompt}
                </button>
              ))}
            </div>
          </div>
        ) : (
          messages.map((msg, idx) => (
            <div
              key={idx}
              className={`flex ${msg.role === 'user' ? 'justify-end' : 'justify-start'}`}
            >
              <div
                className={`max-w-[82%] rounded-2xl px-4 py-3 text-sm whitespace-pre-wrap ${
                  msg.role === 'user'
                    ? 'bg-indigo-600 text-white'
                    : 'bg-slate-100 text-slate-800 border border-slate-200'
                }`}
              >
                {msg.role === 'assistant' && msg.activities && msg.activities.length > 0 && (
                  <div className="mb-2 flex flex-wrap gap-1.5">
                    {msg.activities.map((act, aIdx) => (
                      <span
                        key={aIdx}
                        className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-white border border-slate-200 text-[10px] font-medium text-slate-600"
                      >
                        <Sparkles className="w-2.5 h-2.5 text-indigo-500" />
                        {act}
                      </span>
                    ))}
                  </div>
                )}
                <p>{msg.content}</p>
                {msg.role === 'assistant' && msg.sources && msg.sources.length > 0 && (
                  <div className="mt-2.5 pt-2 border-t border-slate-200 flex flex-wrap items-center gap-1.5">
                    <span className="text-[10px] font-semibold uppercase tracking-wider text-slate-500">
                      Sources:
                    </span>
                    {msg.sources.map((src, sIdx) => (
                      <span
                        key={sIdx}
                        className="inline-flex items-center px-2 py-0.5 rounded bg-indigo-50 border border-indigo-200 text-[10px] font-medium text-indigo-700"
                      >
                        {src.title}
                        {src.source && src.source !== src.title ? ` (${src.source})` : ''}
                      </span>
                    ))}
                  </div>
                )}
              </div>
            </div>
          ))
        )}

        {sending && (
          <div className="flex justify-start">
            <div className="rounded-2xl px-4 py-3 bg-indigo-50 border border-indigo-100 text-xs text-indigo-700 flex items-center gap-2">
              <Loader2 className="w-3.5 h-3.5 animate-spin" />
              <span>{ROLE_PENDING_ACTIVITIES[role] || 'Checking onboarding information...'}</span>
            </div>
          </div>
        )}
      </div>

      <form
        onSubmit={(e) => {
          e.preventDefault();
          handleSend();
        }}
        className="p-4 border-t border-slate-200 flex items-center gap-2"
      >
        <input
          type="text"
          value={chatInput}
          onChange={(e) => setChatInput(e.target.value)}
          placeholder="Ask your onboarding assistant..."
          className="flex-1 px-3.5 py-2.5 rounded-lg border border-slate-300 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-500"
        />
        <button
          type="submit"
          disabled={sending || !chatInput.trim()}
          className="inline-flex items-center gap-1.5 px-4 py-2.5 rounded-lg bg-indigo-600 hover:bg-indigo-700 disabled:opacity-50 text-white text-sm font-semibold"
        >
          {sending ? <Loader2 className="w-4 h-4 animate-spin" /> : <Send className="w-4 h-4" />}
          Send
        </button>
      </form>

      <ConfirmDialog
        open={confirmClear}
        title="Clear Conversation"
        message="Delete this conversation history? This cannot be undone."
        confirmLabel="Clear"
        tone="danger"
        onCancel={() => setConfirmClear(false)}
        onConfirm={async () => {
          setConfirmClear(false);
          await handleClearConversation();
        }}
      />
    </div>
  );
}
