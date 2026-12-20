import React from 'react';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import OrganizationEmailVerificationPage from './OrganizationEmailVerificationPage';

const service = vi.hoisted(() => ({ verify: vi.fn() }));

vi.mock('../services/authService', () => ({
  verifyEmail: (...args) => service.verify(...args),
}));

vi.mock('framer-motion', async () => {
  const ReactModule = await import('react');
  const Motion = ReactModule.forwardRef(({ children, ...props }, ref) =>
    ReactModule.createElement('div', { ref, ...props }, children)
  );
  return { motion: { div: Motion } };
});

function renderPage(entry = '/verify-email?token=secure-token-value') {
  return render(
    <MemoryRouter initialEntries={[entry]}>
      <Routes>
        <Route path="/verify-email" element={<OrganizationEmailVerificationPage />} />
        <Route path="/login" element={<div>Sign in</div>} />
      </Routes>
    </MemoryRouter>
  );
}

describe('OrganizationEmailVerificationPage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    service.verify.mockResolvedValue({ data: { verified: true } });
  });

  it('requires explicit confirmation and sends the URL token', async () => {
    const user = userEvent.setup();
    renderPage();
    expect(service.verify).not.toHaveBeenCalled();
    await user.click(screen.getByRole('button', { name: /verify email/i }));
    await waitFor(() => expect(service.verify).toHaveBeenCalledWith('secure-token-value'));
    expect(await screen.findByText(/email verified/i)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /continue to login/i })).toHaveAttribute('href', '/login');
  });

  it('handles a missing token safely', () => {
    renderPage('/verify-email');
    expect(screen.getByRole('alert')).toHaveTextContent(/needs a verification link/i);
    expect(service.verify).not.toHaveBeenCalled();
  });

  it('handles invalid or expired tokens without exposing the token', async () => {
    service.verify.mockRejectedValue({ status: 400 });
    const user = userEvent.setup();
    renderPage();
    await user.click(screen.getByRole('button', { name: /verify email/i }));
    expect(await screen.findByRole('alert')).toHaveTextContent(/invalid, expired, or already used/i);
    expect(screen.queryByText('secure-token-value')).not.toBeInTheDocument();
    expect(localStorage.getItem('verification_token')).toBeNull();
    expect(sessionStorage.getItem('verification_token')).toBeNull();
  });

  it('prevents duplicate verification submissions', async () => {
    let resolveRequest;
    service.verify.mockReturnValue(new Promise((resolve) => { resolveRequest = resolve; }));
    const user = userEvent.setup();
    renderPage();
    const button = screen.getByRole('button', { name: /verify email/i });
    await user.click(button);
    await user.click(screen.getByRole('button', { name: /verifying/i }));
    expect(service.verify).toHaveBeenCalledTimes(1);
    resolveRequest({ data: { verified: true } });
  });
});
