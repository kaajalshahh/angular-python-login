export interface User {
  id: number;
  name: string;
  email: string;
  is_verified: boolean;
  login_count: number;
  last_login_at: string | null;
  created_at: string;
}

export interface CaptchaResponse {
  captcha_id: string;
  image_data_url: string;
}

export interface LoginHistoryItem {
  ip_address: string;
  logged_in_at: string;
}

export interface DashboardResponse {
  user: User;
  total_users: number;
  recent_logins: LoginHistoryItem[];
}

export interface SignupResponse {
  message: string;
  verification_required: boolean;
  dev_verification_code?: string | null;
}

export interface AuthResponse {
  user: User;
}

export interface LoginPayload {
  email: string;
  password: string;
  captcha_id: string;
  captcha_answer: string;
}

export interface SignupPayload {
  name: string;
  email: string;
  password: string;
  captcha_id: string;
  captcha_answer: string;
}

export interface VerifyEmailPayload {
  email: string;
  code: string;
}
