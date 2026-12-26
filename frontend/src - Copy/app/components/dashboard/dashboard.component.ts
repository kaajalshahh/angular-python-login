import { Component, inject, OnInit, signal } from '@angular/core';
import { Router } from '@angular/router';
import { AuthService } from '../../services/auth.service';
import { DashboardResponse } from '../../models/auth.models';

@Component({
  selector: 'app-dashboard',
  standalone: true,
  templateUrl: './dashboard.component.html',
  styleUrl: './dashboard.component.css',
})
export class DashboardComponent implements OnInit {
  private readonly authService = inject(AuthService);
  private readonly router = inject(Router);

  readonly user = this.authService.currentUser;
  readonly dashboard = signal<DashboardResponse | null>(null);
  readonly successMessage = signal<string>(
    this.router.getCurrentNavigation()?.extras.state?.['loginSuccess'] ||
      history.state?.loginSuccess
      ? 'Login successful! Welcome back.'
      : ''
  );
  errorMessage = '';

  ngOnInit(): void {
    this.authService.getDashboard().subscribe({
      next: (data) => {
        this.dashboard.set(data);
        if (this.successMessage()) {
          this.successMessage.set(`Login successful! Welcome back, ${data.user.name}.`);
        }
      },
      error: (err) => {
        if (err.status === 401) {
          this.logout();
        } else {
          this.errorMessage = 'Could not load dashboard data from the backend.';
        }
      },
    });
  }

  logout(): void {
    this.authService.logout().subscribe(() => {
      this.router.navigate(['/']);
    });
  }
}
