import { HttpErrorResponse, HttpInterceptorFn } from '@angular/common/http';
import { inject } from '@angular/core';
import { catchError, switchMap, throwError } from 'rxjs';
import { AuthService } from '../services/auth.service';

function readCookie(name: string): string | null {
  const match = document.cookie.match(new RegExp(`(?:^|; )${name}=([^;]*)`));
  return match ? decodeURIComponent(match[1]) : null;
}

export const authInterceptor: HttpInterceptorFn = (req, next) => {
  const authService = inject(AuthService);
  const csrfToken = readCookie('csrf_token');

  let authReq = req.clone({ withCredentials: true });
  if (csrfToken && req.method !== 'GET' && req.method !== 'HEAD') {
    authReq = authReq.clone({
      setHeaders: {
        'X-CSRF-Token': csrfToken,
      },
    });
  }

  return next(authReq).pipe(
    catchError((err: HttpErrorResponse) => {
      const isAuthEndpoint =
        req.url.includes('/auth/login') ||
        req.url.includes('/auth/signup') ||
        req.url.includes('/auth/refresh') ||
        req.url.includes('/auth/verify-email') ||
        req.url.includes('/auth/logout');

      if (err.status === 401 && !isAuthEndpoint) {
        return authService.refreshSession().pipe(
          switchMap(() => {
            const refreshedCsrf = readCookie('csrf_token');
            let retryReq = req.clone({ withCredentials: true });
            if (refreshedCsrf && req.method !== 'GET' && req.method !== 'HEAD') {
              retryReq = retryReq.clone({
                setHeaders: { 'X-CSRF-Token': refreshedCsrf },
              });
            }
            return next(retryReq);
          }),
          catchError((refreshErr) => {
            authService.clearLocalUser();
            return throwError(() => refreshErr);
          })
        );
      }

      return throwError(() => err);
    })
  );
};
