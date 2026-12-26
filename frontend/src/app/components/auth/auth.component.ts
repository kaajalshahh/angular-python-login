import { Component, inject, OnInit, signal } from '@angular/core';
import {
  AbstractControl,
  FormBuilder,
  ReactiveFormsModule,
  ValidationErrors,
  Validators,
} from '@angular/forms';
import { ActivatedRoute, Router } from '@angular/router';
import { HttpErrorResponse } from '@angular/common/http';
import { AuthService } from '../../services/auth.service';

type AuthMode = 'login' | 'signup' | 'verify';

const STRONG_PASSWORD_PATTERN =
  /^(?=.*[a-z])(?=.*[A-Z])(?=.*\d)(?=.*[^A-Za-z0-9]).{8,}$/;

function passwordsMatchValidator(group: AbstractControl): ValidationErrors | null {
  const password = group.get('password')?.value;
  const confirmPassword = group.get('confirmPassword')?.value;
  if (password && confirmPassword && password !== confirmPassword) {
    return { passwordMismatch: true };
  }
  return null;
}

@Component({
  selector: 'app-auth',
  standalone: true,
  imports: [ReactiveFormsModule],
  templateUrl: './auth.component.html',
  styleUrl: './auth.component.css',
})
export class AuthComponent implements OnInit {
  private readonly fb = inject(FormBuilder);
  private readonly authService = inject(AuthService);
  private readonly router = inject(Router);
  private readonly route = inject(ActivatedRoute);

  readonly mode = signal<AuthMode>('login');
  readonly captchaId = signal<string>('');
  readonly captchaImageUrl = signal<string>('');
  readonly pendingEmail = signal<string>('');
  readonly infoMessage = signal<string>('');
  isSubmitting = false;
  errorMessage = '';

  readonly loginForm = this.fb.nonNullable.group({
    email: ['', [Validators.required, Validators.email]],
    password: ['', [Validators.required]],
    captchaAnswer: ['', [Validators.required]],
  });

  readonly signupForm = this.fb.nonNullable.group(
    {
      name: ['', [Validators.required, Validators.minLength(2)]],
      email: ['', [Validators.required, Validators.email]],
      password: [
        '',
        [
          Validators.required,
          Validators.minLength(8),
          Validators.pattern(STRONG_PASSWORD_PATTERN),
        ],
      ],
      confirmPassword: ['', [Validators.required]],
      captchaAnswer: ['', [Validators.required]],
    },
    { validators: passwordsMatchValidator }
  );

  readonly verifyForm = this.fb.nonNullable.group({
    code: ['', [Validators.required, Validators.pattern(/^\d{6}$/)]],
  });

  ngOnInit(): void {
    const initialMode = this.route.snapshot.data['mode'] as AuthMode | undefined;
    if (initialMode === 'signup' || initialMode === 'login') {
      this.mode.set(initialMode);
    }
    this.refreshCaptcha();
  }

  refreshCaptcha(): void {
    this.loginForm.controls.captchaAnswer.reset('');
    this.signupForm.controls.captchaAnswer.reset('');
    this.authService.getCaptcha().subscribe({
      next: (res) => {
        this.captchaId.set(res.captcha_id);
        this.captchaImageUrl.set(res.image_data_url);
      },
      error: () => {
        this.errorMessage = 'Could not load CAPTCHA from backend.';
      },
    });
  }

  switchMode(nextMode: 'login' | 'signup'): void {
    if (this.mode() === nextMode) {
      return;
    }
    this.mode.set(nextMode);
    this.errorMessage = '';
    this.infoMessage.set('');
    this.isSubmitting = false;
    this.refreshCaptcha();
  }

  onLoginSubmit(): void {
    this.errorMessage = '';
    this.infoMessage.set('');
    if (this.loginForm.invalid) {
      this.loginForm.markAllAsTouched();
      return;
    }

    const { email, password, captchaAnswer } = this.loginForm.getRawValue();
    this.isSubmitting = true;
    this.authService
      .login({
        email,
        password,
        captcha_id: this.captchaId(),
        captcha_answer: captchaAnswer,
      })
      .subscribe({
        next: () => {
          this.isSubmitting = false;
          this.infoMessage.set('Login successful! Redirecting to dashboard...');
          this.router.navigate(['/dashboard'], {
            state: { loginSuccess: true },
          });
        },
        error: (err: HttpErrorResponse) => {
          this.isSubmitting = false;
          this.errorMessage =
            err.error?.detail ?? 'Unable to sign in. Please try again.';
          if (err.status === 403) {
            this.pendingEmail.set(email.trim().toLowerCase());
            this.mode.set('verify');
          } else {
            this.refreshCaptcha();
          }
        },
      });
  }

  onSignupSubmit(): void {
    this.errorMessage = '';
    this.infoMessage.set('');
    if (this.signupForm.invalid) {
      this.signupForm.markAllAsTouched();
      return;
    }

    const { name, email, password, captchaAnswer } = this.signupForm.getRawValue();
    this.isSubmitting = true;
    this.authService
      .signup({
        name,
        email,
        password,
        captcha_id: this.captchaId(),
        captcha_answer: captchaAnswer,
      })
      .subscribe({
        next: (res) => {
          this.isSubmitting = false;
          this.pendingEmail.set(email.trim().toLowerCase());
          const devHint = res.dev_verification_code
            ? ` (Dev code: ${res.dev_verification_code})`
            : '';
          this.infoMessage.set(`${res.message}${devHint}`);
          this.verifyForm.reset({ code: '' });
          this.mode.set('verify');
        },
        error: (err: HttpErrorResponse) => {
          this.isSubmitting = false;
          this.errorMessage =
            err.error?.detail ?? 'Unable to create account. Please try again.';
          this.refreshCaptcha();
        },
      });
  }

  onVerifySubmit(): void {
    this.errorMessage = '';
    if (this.verifyForm.invalid) {
      this.verifyForm.markAllAsTouched();
      return;
    }

    this.isSubmitting = true;
    this.authService
      .verifyEmail({
        email: this.pendingEmail(),
        code: this.verifyForm.getRawValue().code.trim(),
      })
      .subscribe({
        next: () => {
          this.isSubmitting = false;
          this.infoMessage.set('Login successful! Redirecting to dashboard...');
          this.router.navigate(['/dashboard'], {
            state: { loginSuccess: true },
          });
        },
        error: (err: HttpErrorResponse) => {
          this.isSubmitting = false;
          this.errorMessage =
            err.error?.detail ?? 'Invalid or expired verification code.';
        },
      });
  }
}
