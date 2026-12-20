import React from 'react';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { beforeEach, expect, it, vi } from 'vitest';

import ResetPasswordPage from './ResetPasswordPage';

const service = vi.hoisted(() => ({ reset: vi.fn() }));
vi.mock('../services/authService', () => ({ resetPassword: (...args) => service.reset(...args) }));
vi.mock('./RecoveryLayout', () => ({ default: ({ children }) => <main>{children}</main> }));

function renderReset() {
  return render(
    <MemoryRouter initialEntries={['/reset-password?token=opaque-secret']}>
      <Routes><Route path="/reset-password" element={<ResetPasswordPage />} /></Routes>
    </MemoryRouter>
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  service.reset.mockResolvedValue({ data: { success: true } });
});

it('toggles password and confirmation visibility independently', async () => {
  const user = userEvent.setup();
  renderReset();
  const password = screen.getByLabelText(/^new password$/i);
  const confirmation = screen.getByLabelText(/confirm new password/i);
  expect(password).toHaveAttribute('type', 'password');
  expect(confirmation).toHaveAttribute('type', 'password');
  await user.click(screen.getByRole('button', { name: 'Show new password' }));
  expect(password).toHaveAttribute('type', 'text');
  expect(confirmation).toHaveAttribute('type', 'password');
  await user.click(screen.getByRole('button', { name: 'Show confirm password' }));
  expect(confirmation).toHaveAttribute('type', 'text');
});

it('shows an invalid-link state with a way to request another link', async () => {
  service.reset.mockRejectedValueOnce({ status: 400 });
  const user = userEvent.setup();
  renderReset();
  await user.type(screen.getByLabelText(/^new password$/i), 'StrongPass1!');
  await user.type(screen.getByLabelText(/confirm new password/i), 'StrongPass1!');
  await user.click(screen.getByRole('button', { name: /update password/i }));
  expect(await screen.findByRole('alert')).toHaveTextContent(/invalid, expired, or already used/i);
  expect(screen.getByRole('link', { name: /request a reset link/i })).toHaveAttribute('href', '/forgot-password');
  expect(screen.queryByLabelText(/^new password$/i)).not.toBeInTheDocument();
});
