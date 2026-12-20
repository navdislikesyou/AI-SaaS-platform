/** Organization onboarding calls and frontend feature configuration. */

import { apiClient } from './api';

/**
 * Return whether the frontend should expose self-service registration.
 *
 * The backend remains authoritative and independently defaults to disabled.
 */
export function isOrganizationRegistrationEnabled() {
  return String(import.meta.env.VITE_ORGANIZATION_REGISTRATION_ENABLED).toLowerCase() === 'true';
}

/** Register an organization and its first administrator without authentication. */
export function registerOrganization(payload) {
  return apiClient.post('/organizations/register', payload, { skipAuth: true });
}

export const organizationService = {
  registerOrganization,
  isOrganizationRegistrationEnabled,
};
