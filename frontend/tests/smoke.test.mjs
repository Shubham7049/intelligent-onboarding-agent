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
