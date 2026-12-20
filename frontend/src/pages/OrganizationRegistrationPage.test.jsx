import React from 'react';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import OrganizationRegistrationPage from './OrganizationRegistrationPage';

const service = vi.hoisted(() => ({
  enabled: true,
  register: vi.fn(),
  resend: vi.fn(),
}));

vi.mock('../services/organizationService', () => ({
  isOrganizationRegistrationEnabled: () => service.enabled,
  registerOrganization: (...args) => service.register(...args),
  resendVerification: (...args) => service.resend(...args),
}));

vi.mock('../services/authService', () => ({
  resendVerification: (...args) => service.resend(...args),
}));

vi.mock('framer-motion', async () => {
  const ReactModule = await import('react');
  const ANIMATION_PROPS = new Set(['initial', 'animate', 'exit', 'transition']);
  const Motion = ReactModule.forwardRef(({ children, ...props }, ref) => {
    const domProps = Object.fromEntries(Object.entries(props).filter(([key]) => !ANIMATION_PROPS.has(key)));
    return ReactModule.createElement('div', { ref, ...domProps }, children);
  });
  return { motion: { div: Motion, p: Motion }, AnimatePresence: ({ children }) => children };
});

function renderPage() {
  return render(
    <MemoryRouter initialEntries={['/register']}>
      <Routes>
        <Route path="/register" element={<OrganizationRegistrationPage />} />
        <Route path="/login" element={<div>Sign in</div>} />
      </Routes>
    </MemoryRouter>
  );
}

const valid = {
  name: 'Northwind',
  slug: 'northwind',
  fullName: 'Ada Admin',
  email: 'admin@example.com',
  password: 'ValidPassword1!',
};

describe('OrganizationRegistrationPage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    service.enabled = true;
    service.register.mockResolvedValue({ data: { organization: { name: 'Northwind' } } });
    service.resend.mockResolvedValue({ data: { accepted: true, cooldown_seconds: 300 } });
  });

  it('suggests a slug and preserves a manually edited slug', async () => {
    const user = userEvent.setup();
    renderPage();
    const name = screen.getByLabelText(/organization name/i);
    const slug = screen.getByLabelText(/organization slug/i);
    await user.type(name, 'Northwind & Co');
    expect(slug).toHaveValue('northwind-co');
    await user.clear(slug);
    await user.type(slug, 'custom-slug');
    await user.type(name, ' Group');
    expect(slug).toHaveValue('custom-slug');
  });

  it('validates password and confirmation before posting', async () => {
    const user = userEvent.setup();
    renderPage();
    await user.type(screen.getByLabelText(/organization name/i), valid.name);
    await user.type(screen.getByLabelText(/full name/i), valid.fullName);
    await user.type(screen.getByLabelText(/email address/i), valid.email);
    await user.type(screen.getByLabelText(/^password$/i), 'weak');
    await user.type(screen.getByLabelText(/confirm password/i), 'different');
    await user.click(screen.getByRole('button', { name: /create workspace/i }));
    expect(await screen.findByText(/meet all password requirements/i)).toBeInTheDocument();
    expect(screen.getByText(/passwords do not match/i)).toBeInTheDocument();
    expect(service.register).not.toHaveBeenCalled();
  });

  it('sends only the backend contract and shows success without authenticating', async () => {
    const user = userEvent.setup();
    renderPage();
    await user.type(screen.getByLabelText(/organization name/i), valid.name);
    const slug = screen.getByLabelText(/organization slug/i);
    await user.clear(slug);
    await user.type(slug, valid.slug);
    await user.type(screen.getByLabelText(/full name/i), valid.fullName);
    await user.type(screen.getByLabelText(/email address/i), valid.email);
    await user.type(screen.getByLabelText(/^password$/i), valid.password);
    await user.type(screen.getByLabelText(/confirm password/i), valid.password);
    await user.click(screen.getByRole('button', { name: /create workspace/i }));
    await waitFor(() => expect(service.register).toHaveBeenCalledTimes(1));
    expect(service.register.mock.calls[0][0]).toEqual({
      organization_name: valid.name,
      organization_slug: valid.slug,
      admin_full_name: valid.fullName,
      admin_email: valid.email,
      password: valid.password,
      confirm_password: valid.password,
    });
    expect(screen.getByText(/workspace created/i)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /continue to sign in/i })).toHaveAttribute('href', '/login');
  });

  it('handles duplicate and unavailable responses', async () => {
    const user = userEvent.setup();
    service.register.mockRejectedValueOnce({ status: 409 });
    renderPage();
    for (const [label, value] of [[/organization name/i, valid.name], [/full name/i, valid.fullName], [/email address/i, valid.email], [/^password$/i, valid.password], [/confirm password/i, valid.password]]) await user.type(screen.getByLabelText(label), value);
    await user.click(screen.getByRole('button', { name: /create workspace/i }));
    expect(await screen.findByText(/already in use/i)).toBeInTheDocument();
  });

  it('does not expose the page when the frontend flag is disabled', () => {
    service.enabled = false;
    renderPage();
    expect(screen.getByText(/registration unavailable/i)).toBeInTheDocument();
    expect(screen.queryByLabelText(/organization name/i)).not.toBeInTheDocument();
  });

  it.each(['accepted', 'failed'])('shows %s dispatch feedback and supports safe resend', async (dispatch) => {
    const user = userEvent.setup();
    service.register.mockResolvedValue({
      data: {
        organization: { name: 'Northwind' },
        administrator: { email: valid.email },
        verification_required: true,
        verification_email_status: dispatch,
      },
    });
    renderPage();
    await user.type(screen.getByLabelText(/organization name/i), valid.name);
    await user.type(screen.getByLabelText(/full name/i), valid.fullName);
    await user.type(screen.getByLabelText(/email address/i), valid.email);
    await user.type(screen.getByLabelText(/^password$/i), valid.password);
    await user.type(screen.getByLabelText(/confirm password/i), valid.password);
    await user.click(screen.getByRole('button', { name: /create workspace/i }));

    expect(await screen.findByText(dispatch === 'accepted'
      ? /email service accepted/i : /couldn’t send the verification email/i)).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /resend verification email/i }));
    expect(service.resend).toHaveBeenCalledWith(valid.email);
    expect(service.register).toHaveBeenCalledTimes(1);
    expect(screen.getByRole('button', { name: /resend available in 300s/i })).toBeDisabled();
    expect(await screen.findByText(/if verification is required/i)).toBeInTheDocument();
  });
});
