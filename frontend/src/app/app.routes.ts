import { Routes } from '@angular/router';
import { authGuard, guestGuard } from './guards/auth.guard';
import { AuthComponent } from './components/auth/auth.component';
import { DashboardComponent } from './components/dashboard/dashboard.component';

export const routes: Routes = [
  {
    path: '',
    component: AuthComponent,
    canActivate: [guestGuard],
    data: { mode: 'login' },
  },
  {
    path: 'login',
    component: AuthComponent,
    canActivate: [guestGuard],
    data: { mode: 'login' },
  },
  {
    path: 'signup',
    component: AuthComponent,
    canActivate: [guestGuard],
    data: { mode: 'signup' },
  },
  {
    path: 'dashboard',
    component: DashboardComponent,
    canActivate: [authGuard],
  },
  { path: '**', redirectTo: '' },
];
