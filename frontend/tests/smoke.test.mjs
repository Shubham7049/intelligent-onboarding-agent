import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const srcDir = path.resolve(__dirname, '../src');

test('all expected pages and components exist', () => {
  const expectedFiles = [
    'App.jsx',
    'api/client.js',
    'context/AuthContext.jsx',
    'components/Layout.jsx',
    'components/ProtectedRoute.jsx',
    'components/NotificationsBell.jsx',
    'components/StatusBadge.jsx',
    'components/SubmittedDocumentCard.jsx',
    'components/EmployeeDetailPanel.jsx',
    'components/StatCard.jsx',
    'components/ConfirmDialog.jsx',
    'components/EmployeeManagementPanel.jsx',
    'components/AssignTaskModal.jsx',
    'components/PersonalInfoFormPanel.jsx',
    'components/BankDetailsFormPanel.jsx',
    'components/AIAssistantPanel.jsx',
    'pages/LoginPage.jsx',
    'pages/SetupPasswordPage.jsx',
    'pages/AdminDashboard.jsx',
    'pages/HRDashboard.jsx',
    'pages/ManagerDashboard.jsx',
    'pages/EmployeeDashboard.jsx',
  ];
  for (const rel of expectedFiles) {
    assert.equal(fs.existsSync(path.join(srcDir, rel)), true, `Missing frontend file: ${rel}`);
  }
});

test('frontend code never embeds GROQ_API_KEY or backend secrets', () => {
  const walk = (dir) => {
    for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
      const full = path.join(dir, entry.name);
      if (entry.isDirectory()) walk(full);
      else if (/\.(js|jsx|ts|tsx)$/.test(entry.name)) {
        const content = fs.readFileSync(full, 'utf8');
        assert.equal(content.includes('GROQ_API_KEY'), false, `Secret reference in ${full}`);
        assert.equal(content.includes('MONGODB_URI'), false, `Mongo URI reference in ${full}`);
      }
    }
  };
  walk(srcDir);
});

test('App.jsx defines routes for all four roles and setup-password', () => {
  const appSource = fs.readFileSync(path.join(srcDir, 'App.jsx'), 'utf8');
  for (const routePath of ['/login', '/setup-password', '/admin', '/hr', '/manager', '/employee']) {
    assert.equal(appSource.includes(routePath), true, `Missing route: ${routePath}`);
  }
});

test('AdminDashboard and EmployeeManagementPanel implement Admin-gated HR assignment & workload UI', () => {
  const adminSrc = fs.readFileSync(path.join(srcDir, 'pages/AdminDashboard.jsx'), 'utf8');
  const panelSrc = fs.readFileSync(path.join(srcDir, 'components/EmployeeManagementPanel.jsx'), 'utf8');

  assert.equal(adminSrc.includes('hr_workload'), true, 'AdminDashboard should render hr_workload overview');
  assert.equal(adminSrc.includes('Unassigned Employees'), true, 'AdminDashboard should display unassigned employee count');
  assert.equal(panelSrc.includes("currentUser?.role === 'ADMIN'"), true, 'HR assignment controls must be gated to ADMIN');
  assert.equal(panelSrc.includes('ConfirmDialog'), true, 'Reassignment confirmation dialog must be used');
});

test('HRDashboard reflects assigned HR workload, Pending default document filter, and empty states', () => {
  const hrSrc = fs.readFileSync(path.join(srcDir, 'pages/HRDashboard.jsx'), 'utf8');
  assert.equal(hrSrc.includes('Assigned Employees'), true, 'HRDashboard should display Assigned Employees card');
  assert.equal(hrSrc.includes('No Employees Assigned Yet'), true, 'HRDashboard should render an empty state for 0 assigned hires');
  assert.equal(hrSrc.includes('SubmittedDocumentCard'), true, 'HRDashboard should render SubmittedDocumentCard');
  assert.equal(hrSrc.includes("useState('pending')"), true, 'HRDashboard must default docStatusFilter to pending');
  assert.equal(hrSrc.includes('<option value="pending">Pending</option>'), true);
  assert.equal(hrSrc.includes('<option value="approved">Approved</option>'), true);
  assert.equal(hrSrc.includes('<option value="rejected">Rejected</option>'), true);
  assert.equal(hrSrc.includes('<option value="reupload_requested">Re-upload Requested</option>'), true);
  assert.equal(hrSrc.includes('<option value="">All Documents</option>'), true);
});

test('SubmittedDocumentCard renders actions conditionally by backend document status', async () => {
  const React = await import('react');
  const { renderToStaticMarkup } = await import('react-dom/server');
  const { createServer } = await import('vite');

  const vite = await createServer({
    root: path.resolve(__dirname, '..'),
    server: { middlewareMode: true },
    appType: 'custom',
    logLevel: 'silent',
  });

  try {
    const mod = await vite.ssrLoadModule('/src/components/SubmittedDocumentCard.jsx');
    const SubmittedDocumentCard = mod.default;

    const baseDoc = {
      id: 'doc-1',
      title: 'Passport',
      doc_type: 'Identity Proof',
      file_name: 'passport.pdf',
      employee_name: 'Jordan Patel',
      employee_department: 'Engineering',
      submission_notes: 'Front and back uploaded',
    };

    // 1. PENDING: Download, Notes input, Approve, and Reject are all visible
    const pendingHtml = renderToStaticMarkup(
      React.createElement(SubmittedDocumentCard, {
        doc: { ...baseDoc, status: 'pending' },
        noteValue: 'Looks clear',
        onDownload: () => {},
      })
    );
    assert.equal(pendingHtml.includes('Download'), true);
    assert.equal(pendingHtml.includes('Notes / rejection reason'), true);
    assert.equal(pendingHtml.includes('>Approve<') || pendingHtml.includes('Approve</button>'), true);
    assert.equal(pendingHtml.includes('Reject</button>'), true);
    assert.equal(pendingHtml.includes('bg-amber-50'), true);

    // 2. PENDING + verifying: buttons are disabled to prevent duplicate submissions
    const verifyingHtml = renderToStaticMarkup(
      React.createElement(SubmittedDocumentCard, {
        doc: { ...baseDoc, status: 'pending' },
        isVerifying: true,
        onDownload: () => {},
      })
    );
    assert.equal(verifyingHtml.includes('disabled=""'), true);
    assert.equal(verifyingHtml.includes('Updating...'), true);

    // 3. APPROVED: Download + green Approved badge shown; Approve, Reject, and input hidden
    const approvedHtml = renderToStaticMarkup(
      React.createElement(SubmittedDocumentCard, {
        doc: { ...baseDoc, status: 'approved', review_notes: 'Verified clearly' },
        onDownload: () => {},
      })
    );
    assert.equal(approvedHtml.includes('Download'), true);
    assert.equal(approvedHtml.includes('bg-emerald-50'), true);
    assert.equal(approvedHtml.includes('approved'), true);
    assert.equal(approvedHtml.includes('Approve</button>'), false);
    assert.equal(approvedHtml.includes('Reject</button>'), false);
    assert.equal(approvedHtml.includes('Notes / rejection reason'), false);
    assert.equal(approvedHtml.includes('Verified clearly'), true);

    // 4. REJECTED: Download + red Rejected badge + Rejection Reason shown; Approve/Reject/input hidden
    const rejectedHtml = renderToStaticMarkup(
      React.createElement(SubmittedDocumentCard, {
        doc: { ...baseDoc, status: 'rejected', rejection_reason: 'Image blurry, re-upload clear copy' },
        onDownload: () => {},
      })
    );
    assert.equal(rejectedHtml.includes('Download'), true);
    assert.equal(rejectedHtml.includes('bg-rose-50'), true);
    assert.equal(rejectedHtml.includes('Rejection Reason: Image blurry, re-upload clear copy'), true);
    assert.equal(rejectedHtml.includes('Approve</button>'), false);
    assert.equal(rejectedHtml.includes('Reject</button>'), false);
    assert.equal(rejectedHtml.includes('Notes / rejection reason'), false);

    // 5. REUPLOAD REQUESTED: Amber Re-upload Requested badge + message; Approve/Reject/input hidden
    const reuploadHtml = renderToStaticMarkup(
      React.createElement(SubmittedDocumentCard, {
        doc: { ...baseDoc, status: 'reupload_requested', rejection_reason: 'Signature missing' },
        onDownload: () => {},
      })
    );
    assert.equal(reuploadHtml.includes('Download'), true);
    assert.equal(reuploadHtml.includes('bg-amber-50'), true);
    assert.equal(reuploadHtml.includes('Re-upload Requested'), true);
    assert.equal(reuploadHtml.includes('Re-upload Reason: Signature missing'), true);
    assert.equal(reuploadHtml.includes('Approve</button>'), false);
    assert.equal(reuploadHtml.includes('Reject</button>'), false);
    assert.equal(reuploadHtml.includes('Notes / rejection reason'), false);

    // 6. Filter preservation & immediate list synchronization on Approve / Reject
    const applyDocumentVerificationUpdate = mod.applyDocumentVerificationUpdate;
    const docsList = [
      { ...baseDoc, id: 'd1', status: 'pending' },
      { ...baseDoc, id: 'd2', status: 'pending', title: 'Address Bill' },
    ];
    // Pending filter removes newly approved doc immediately without changing filter
    const afterPendingApprove = applyDocumentVerificationUpdate(
      docsList,
      { id: 'd1', status: 'approved', review_notes: 'OK' },
      'pending'
    );
    assert.deepEqual(
      afterPendingApprove.map((d) => d.id),
      ['d2']
    );

    // All Documents filter keeps doc in place with updated status & hidden buttons
    const afterAllReject = applyDocumentVerificationUpdate(
      docsList,
      { id: 'd1', status: 'rejected', rejection_reason: 'Blurry scan' },
      ''
    );
    assert.equal(afterAllReject.length, 2);
    assert.equal(afterAllReject[0].status, 'rejected');
    const updatedCardHtml = renderToStaticMarkup(
      React.createElement(SubmittedDocumentCard, {
        doc: afterAllReject[0],
        onDownload: () => {},
      })
    );
    assert.equal(updatedCardHtml.includes('Approve</button>'), false);
    assert.equal(updatedCardHtml.includes('Reject</button>'), false);
    assert.equal(updatedCardHtml.includes('Rejection Reason: Blurry scan'), true);
  } finally {
    await vite.close();
  }
});

test('EmployeeDetailPanel renders overview, stats, masked bank, disambiguated policies, checklist, docs, and audit trail', async () => {
  const React = await import('react');
  const { renderToStaticMarkup } = await import('react-dom/server');
  const { createServer } = await import('vite');

  const vite = await createServer({
    root: path.resolve(__dirname, '..'),
    server: { middlewareMode: true },
    appType: 'custom',
    logLevel: 'silent',
  });

  try {
    const mod = await vite.ssrLoadModule('/src/components/EmployeeDetailPanel.jsx');
    const EmployeeDetailPanel = mod.default;

    const sampleDetail = {
      employee: {
        id: 'emp-1',
        full_name: 'Nikhil Rao',
        email: 'nikhil@company.com',
        employment_status: 'onboarding',
        onboarding_status: 'in_progress',
        account_status: 'active',
        joining_date: '2026-12-28',
        hr_id: 'hr-1',
        hr_name: 'HR Alpha',
        hr_email: 'hr1@company.com',
        manager_name: 'Manager Lead',
        location: 'Bengaluru',
        onboarding_progress: 50,
        personal_email: '',
        date_of_birth: '',
        current_address: 'MG Road, Bengaluru',
        permanent_address: '',
        bank_details: {
          bank_name: 'HDFC Bank',
          account_holder_name: 'Nikhil Rao',
          account_number_masked: 'XXXXXXXXXX1234',
          ifsc_code: 'HDFC0001234',
          account_type: 'savings',
          branch_name: 'Indiranagar',
        },
      },
      statistics: {
        total_tasks: 6,
        completed_tasks: 3,
        in_progress_tasks: 1,
        pending_tasks: 2,
        overdue_tasks: 1,
        total_documents: 3,
        documents_pending: 1,
        documents_approved: 1,
        documents_rejected: 1,
        policies_total: 2,
        policies_acknowledged: 1,
        policies_pending: 1,
      },
      policy_acknowledgements: [
        {
          policy_id: 'pol-1111',
          title: 'Leave',
          category: 'Regional Addendum',
          source_type: 'pdf',
          file_name: 'leave_addendum.pdf',
          policy_version: 1,
          acknowledged: false,
          acknowledged_at: null,
          created_at: '2026-12-20T10:00:00Z',
        },
        {
          policy_id: 'pol-2222',
          title: 'Leave',
          category: 'HR Policy',
          source_type: 'seed',
          policy_version: 1,
          acknowledged: true,
          acknowledged_at: '2026-12-21T12:00:00Z',
          created_at: '2026-12-18T10:00:00Z',
        },
      ],
      tasks: [
        {
          id: 'task-1',
          title: 'Complete personal information',
          description: 'Provide address and emergency contacts.',
          due_date: '2026-12-20',
          status: 'pending',
          is_overdue: true,
          task_origin: 'standard',
        },
        {
          id: 'task-2',
          title: 'Submit bank details',
          due_date: '2026-12-25',
          status: 'completed',
          completed_at: '2026-12-21T11:00:00Z',
          is_overdue: false,
          task_origin: 'standard',
        },
      ],
      documents: [
        {
          id: 'doc-p',
          title: 'Passport',
          doc_type: 'Identity Proof',
          file_name: 'passport.pdf',
          status: 'pending',
          created_at: '2026-12-21T09:00:00Z',
        },
        {
          id: 'doc-a',
          title: 'Degree',
          doc_type: 'Educational Certificates',
          file_name: 'degree.pdf',
          status: 'approved',
          created_at: '2026-12-20T09:00:00Z',
        },
      ],
      audit_logs: [
        {
          id: 'aud-1',
          action: 'UPDATE_EMPLOYEE',
          actor_email: 'admin@onboardai.com',
          actor_role: 'ADMIN',
          details: { hr_changed: true, hr_assigned: true },
          created_at: '2026-12-21T10:00:00Z',
        },
      ],
    };

    const adminHtml = renderToStaticMarkup(
      React.createElement(EmployeeDetailPanel, {
        detail: sampleDetail,
        isAdmin: true,
        onAssignHr: () => {},
        onDownloadDoc: () => {},
      })
    );

    assert.equal(adminHtml.includes('Nikhil Rao'), true);
    assert.equal(adminHtml.includes('role="progressbar"'), true);
    assert.equal(adminHtml.includes('50%'), true);
    assert.equal(adminHtml.includes('Reassign HR'), true);
    assert.equal(adminHtml.includes('1 Overdue Task'), true);
    assert.equal(adminHtml.includes('not submitted'), true);
    assert.equal(adminHtml.includes('XXXXXXXXXX1234'), true);
    assert.equal(adminHtml.includes('HDFC0001234'), true);
    assert.equal(adminHtml.includes('Multiple distinct policy records share a title'), true);
    assert.equal(adminHtml.includes('Record #1111'), true);
    assert.equal(adminHtml.includes('Record #2222'), true);
    assert.equal(adminHtml.includes('acknowledged'), true);
    assert.equal(adminHtml.includes('overdue'), true);
    assert.equal(adminHtml.includes('Recent Activity &amp; Audit History (1)'), true);
    assert.equal(adminHtml.includes('HR Assigned / Reassigned'), true);

    // Non-admin HR view must not show Admin Assign/Reassign button
    const hrHtml = renderToStaticMarkup(
      React.createElement(EmployeeDetailPanel, {
        detail: { ...sampleDetail, employee: { ...sampleDetail.employee, bank_details: null } },
        isAdmin: false,
        onAssignHr: () => {},
        onDownloadDoc: () => {},
      })
    );
    assert.equal(hrHtml.includes('Reassign HR'), false);
    assert.equal(hrHtml.includes('Bank details not submitted yet'), true);
  } finally {
    await vite.close();
  }
});
