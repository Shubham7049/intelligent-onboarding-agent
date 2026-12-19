import { createContext, useCallback, useContext, useEffect, useState } from 'react';
import apiClient from '../api/client';

const AuthContext = createContext(null);

export const ROLE_HOME_ROUTES = {
  ADMIN: '/admin',
  HR: '/hr',
  MANAGER: '/manager',
  EMPLOYEE: '/employee',
};

export function AuthProvider({ children }) {
  const [user, setUser] = useState(() => {
    const saved = localStorage.getItem('ioa_user');
    try {
      return saved ? JSON.parse(saved) : null;
    } catch {
      return null;
    }
  });
  const [employee, setEmployee] = useState(null);
  const [loading, setLoading] = useState(Boolean(localStorage.getItem('ioa_token')));

  const refreshProfile = useCallback(async () => {
    const token = localStorage.getItem('ioa_token');
    if (!token) {
      setUser(null);
      setEmployee(null);
      setLoading(false);
      return;
    }
    try {
      const { data } = await apiClient.get('/auth/me');
      setUser(data.user);
      setEmployee(data.employee || null);
      localStorage.setItem('ioa_user', JSON.stringify(data.user));
    } catch {
      localStorage.removeItem('ioa_token');
      localStorage.removeItem('ioa_user');
      setUser(null);
      setEmployee(null);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    refreshProfile();
  }, [refreshProfile]);

  const login = async (email, password) => {
    const { data } = await apiClient.post('/auth/login', { email, password });
    localStorage.setItem('ioa_token', data.access_token);
    localStorage.setItem('ioa_user', JSON.stringify(data.user));
    setUser(data.user);
    await refreshProfile();
    return data.user;
  };

  const logout = async () => {
    try {
      await apiClient.post('/auth/logout');
    } catch {
      // Ignore network errors during logout
    } finally {
      localStorage.removeItem('ioa_token');
      localStorage.removeItem('ioa_user');
      setUser(null);
      setEmployee(null);
    }
  };

  return (
    <AuthContext.Provider value={{ user, employee, loading, login, logout, refreshProfile }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error('useAuth must be used inside AuthProvider');
  return ctx;
}
