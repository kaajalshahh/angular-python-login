import { inject, Injectable, signal } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { catchError, map, Observable, of, tap } from 'rxjs';
import {
  AuthResponse,
  CaptchaResponse,
  DashboardResponse,
  LoginPayload,
  SignupPayload,
  SignupResponse,
  User,
  VerifyEmailPayload,
} from '../models/auth.models';

const API_BASE_URL = 'https://127.0.0.1:8000/api';

@Injectable({
  providedIn: 'root',
})
export class AuthService {
  private readonly http = inject(HttpClient);
  private readonly userSignal = signal<User | null>(null);

  readonly currentUser = this.userSignal.asReadonly();

  getCaptcha(): Observable<CaptchaResponse> {
    return this.http.get<CaptchaResponse>(`${API_BASE_URL}/auth/captcha`);
  }

  signup(payload: SignupPayload): Observable<SignupResponse> {
    return this.http.post<SignupResponse>(`${API_BASE_URL}/auth/signup`, payload);
  }

  verifyEmail(payload: VerifyEmailPayload): Observable<AuthResponse> {
    return this.http
      .post<AuthResponse>(`${API_BASE_URL}/auth/verify-email`, payload)
      .pipe(tap((res) => this.userSignal.set(res.user)));
  }

  login(payload: LoginPayload): Observable<AuthResponse> {
    return this.http
      .post<AuthResponse>(`${API_BASE_URL}/auth/login`, payload)
      .pipe(tap((res) => this.userSignal.set(res.user)));
  }

  refreshSession(): Observable<AuthResponse> {
    return this.http
      .post<AuthResponse>(`${API_BASE_URL}/auth/refresh`, {})
      .pipe(tap((res) => this.userSignal.set(res.user)));
  }

  fetchCurrentUser(): Observable<User> {
    return this.http
      .get<User>(`${API_BASE_URL}/auth/me`)
      .pipe(tap((user) => this.userSignal.set(user)));
  }

  ensureAuthenticated(): Observable<boolean> {
    if (this.userSignal()) {
      return of(true);
    }
    return this.fetchCurrentUser().pipe(
      map(() => true),
      catchError(() => {
        this.userSignal.set(null);
        return of(false);
      })
    );
  }

  getDashboard(): Observable<DashboardResponse> {
    return this.http
      .get<DashboardResponse>(`${API_BASE_URL}/auth/dashboard`)
      .pipe(tap((res) => this.userSignal.set(res.user)));
  }

  logout(): Observable<unknown> {
    return this.http.post(`${API_BASE_URL}/auth/logout`, {}).pipe(
      catchError(() => of(null)),
      tap(() => this.userSignal.set(null))
    );
  }

  clearLocalUser(): void {
    this.userSignal.set(null);
  }
}
