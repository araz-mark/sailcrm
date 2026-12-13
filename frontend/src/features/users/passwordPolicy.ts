/**
 * Client-side mirror of the backend password policy.
 *
 * Source of truth: `AUTH_PASSWORD_*` in `backend/env.development`, enforced by
 * `DataValidator.validate_password_strength` (min length 8, upper, lower,
 * number and special character). Checking here turns a rejected `POST /users`
 * into inline form feedback instead of a 400 "Weak password".
 */
export const passwordRules = [
  { required: true, message: 'Enter a password' },
  { min: 8, message: 'Use at least 8 characters' },
  { max: 128, message: 'Keep the password under 128 characters' },
  { pattern: /[A-Z]/, message: 'Add an uppercase letter' },
  { pattern: /[a-z]/, message: 'Add a lowercase letter' },
  { pattern: /\d/, message: 'Add a number' },
  { pattern: /[!@#$%^&*(),.?":{}|<>]/, message: 'Add a special character' },
]

export const passwordHint =
  'At least 8 characters with upper and lower case, a number and a symbol.'
