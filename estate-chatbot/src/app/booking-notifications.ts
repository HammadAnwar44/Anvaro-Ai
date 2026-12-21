
import {
  Component,
  OnInit,
  signal
} from '@angular/core';

import { CommonModule } from '@angular/common';

import {
  HttpClient,
  HttpErrorResponse,
  HttpHeaders
} from '@angular/common/http';

import { forkJoin, finalize } from 'rxjs';

interface BookingNotification {
  notification_id: number;
  request_id: string;
  property_id: string;
  event_type: string;
  old_date: string | null;
  old_time: string | null;
  new_date: string | null;
  new_time: string | null;
  reason: string | null;
  created_at: string;
  message: string;
  timezone: string;
}

interface NotificationResponse {
  total: number;
  notifications: BookingNotification[];
}

interface ReadStateResponse {
  total: number;
  read_count: number;
  unread_count: number;
  read_notification_ids: number[];
}

interface MarkReadResponse {
  status: string;
  matched_notifications: number;
}

@Component({
  selector: 'app-booking-notifications',
  standalone: true,
  imports: [CommonModule],
  templateUrl: './booking-notifications.html',
  styleUrl: './booking-notifications.css'
})
export class BookingNotificationsComponent implements OnInit {

  readonly open = signal(false);
  readonly loading = signal(false);
  readonly saving = signal(false);
  readonly error = signal('');

  readonly notifications =
    signal<BookingNotification[]>([]);

  readonly unreadCount = signal(0);
  readonly readIds = signal<number[]>([]);

  private readonly api =
    '/v1/browser/booking-notifications';

  private readonly headers = new HttpHeaders({
    'X-Estate-Client': 'estate-angular'
  });

  constructor(
    private readonly http: HttpClient
  ) {}

  ngOnInit(): void {
    this.refresh();
  }

  private options() {
    return {
      headers: this.headers,
      withCredentials: true
    };
  }

  toggle(): void {
    this.open.update(value => !value);

    if (this.open()) {
      this.refresh();
    }
  }

  close(): void {
    this.open.set(false);
  }

  isRead(notificationId: number): boolean {
    return this.readIds().includes(notificationId);
  }

  refresh(): void {
    if (this.loading() || this.saving()) {
      return;
    }

    this.loading.set(true);
    this.error.set('');

    forkJoin({
      notifications:
        this.http.get<NotificationResponse>(
          this.api,
          this.options()
        ),

      readState:
        this.http.get<ReadStateResponse>(
          `${this.api}/read-state`,
          this.options()
        )
    }).pipe(
      finalize(() => {
        this.loading.set(false);
      })
    ).subscribe({

      next: result => {
        this.notifications.set(
          Array.isArray(result.notifications.notifications)
            ? result.notifications.notifications
            : []
        );

        this.readIds.set(
          Array.isArray(result.readState.read_notification_ids)
            ? result.readState.read_notification_ids
            : []
        );

        this.unreadCount.set(
          Math.max(0, result.readState.unread_count)
        );
      },

      error: (error: HttpErrorResponse) => {
        this.error.set(
          error.status === 401
            ? 'Your session has expired. Please sign in again.'
            : 'Unable to load notifications. Please refresh.'
        );
      }
    });
  }

  markOneRead(notificationId: number): void {
    if (
      this.loading() ||
      this.saving() ||
      this.isRead(notificationId)
    ) {
      return;
    }

    this.saveReadState([notificationId]);
  }

  markAllRead(): void {
    if (
      this.loading() ||
      this.saving() ||
      this.unreadCount() === 0
    ) {
      return;
    }

    const ids = this.notifications()
      .filter(item => !this.isRead(item.notification_id))
      .map(item => item.notification_id);

    if (ids.length === 0) {
      return;
    }

    this.saveReadState(ids);
  }

  private saveReadState(ids: number[]): void {
    this.saving.set(true);
    this.error.set('');

    this.http.post<MarkReadResponse>(
      `${this.api}/mark-read`,
      {
        notification_ids: ids.slice(0, 100)
      },
      {
        headers: this.headers,
        withCredentials: true
      }
    ).pipe(
      finalize(() => {
        this.saving.set(false);
      })
    ).subscribe({

      next: () => {
        // The server stores read state in SQLite.
        // Refresh to get the authoritative count.
        this.refresh();
      },

      error: (error: HttpErrorResponse) => {
        this.error.set(
          error.status === 401
            ? 'Your session has expired. Please sign in again.'
            : 'Unable to save read status. Please retry.'
        );
      }
    });
  }

  eventTitle(item: BookingNotification): string {
    switch (item.event_type) {
      case 'confirmed':
        return 'Viewing confirmed';

      case 'rescheduled':
        return 'Viewing rescheduled';

      case 'cancelled':
        return 'Viewing cancelled';

      default:
        return 'Booking update';
    }
  }

  eventIcon(item: BookingNotification): string {
    switch (item.event_type) {
      case 'confirmed':
        return '✓';

      case 'rescheduled':
        return '↻';

      case 'cancelled':
        return '×';

      default:
        return '•';
    }
  }

  appointmentLabel(item: BookingNotification): string {
    if (!item.new_date || !item.new_time) {
      return '';
    }

    const parts = item.new_date.split('-');

    const formatted =
      parts.length === 3
        ? `${parts[2]}/${parts[1]}/${parts[0]}`
        : item.new_date;

    return `${formatted} at ${item.new_time} (UK time)`;
  }
}
