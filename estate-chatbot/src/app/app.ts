
import { Component, OnInit, signal } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';

import {
  HttpClient,
  HttpErrorResponse,
  HttpHeaders
} from '@angular/common/http';

import { finalize } from 'rxjs';

import {
  BookingNotificationsComponent
} from './booking-notifications';

// ==========================================
// ANVARO AI - API TYPES
// ==========================================

interface AuthResponse {
  status: string;
  customer_id: string;
}

interface CurrentCustomer {
  authenticated: boolean;
  customer_id: string;
}

interface ChatResponse {
  agency_id: string;
  session_id: string;
  reply: string;
  sources?: unknown[];
}

interface ChatMessage {
  role: 'user' | 'assistant';
  content: string;
}

interface PropertyListing {
  property_id: string;
  location?: string;
  area?: string;
  address?: string;
  property_type?: string;
  type?: string;
  bedrooms?: number;
  bathrooms?: number;
  rent_pcm?: number | string;
  price_pcm?: number | string;
  price?: number | string;
  description?: string;
  features?: string[] | string;
  available_from?: string;
  availability?: string;
  image_url?: string;
  photo_url?: string;
}

interface PropertyResults {
  agency_id?: string;
  properties: PropertyListing[];
}

interface ViewingRequestResponse {
  status: string;
  request_id: string;
  property_id: string;
  message: string;
}

interface CustomerViewing {
  request_id: string;
  property_id: string;
  request_status: string;
  booking_status: string | null;
  display_status: string;
  appointment_date: string | null;
  appointment_time: string | null;
  timezone: string | null;
  cancellation_reason: string | null;
  created_at: string | number;
}

interface MyViewingsResponse {
  total: number;
  viewings: CustomerViewing[];
}

// ==========================================
// MAIN ANGULAR APPLICATION
// ==========================================

@Component({
  selector: 'app-root',
  standalone: true,
  imports: [
    CommonModule,
    FormsModule,
    BookingNotificationsComponent
  ],
  templateUrl: './app.html',
  styleUrl: './app.css'
})
export class App implements OnInit {

  // API CONFIGURATION

  private readonly api = '/v1/browser';

  private readonly headers = new HttpHeaders({
    'X-Estate-Client': 'estate-angular'
  });

  // CUSTOMER AUTHENTICATION

  readonly authenticated = signal(false);
  readonly checkingSession = signal(true);
  readonly busy = signal(false);

  readonly error = signal('');
  readonly notice = signal('');

  readonly mode = signal<'login' | 'register'>(
    'login'
  );

  readonly customerId = signal('');

  email = '';
  password = '';

  // AI CHAT

  readonly messages = signal<ChatMessage[]>([]);
  readonly sessionId = signal<string | null>(null);
  readonly sending = signal(false);

  messageInput = '';

  // PROPERTIES

  readonly properties = signal<PropertyListing[]>([]);
  readonly loadingProperties = signal(false);
  readonly propertyError = signal('');

  // VIEWING REQUESTS

  readonly requestingViewing = signal(false);
  readonly viewingNotice = signal('');
  readonly lastViewingReference = signal('');

  // MY VIEWINGS

  readonly workspace = signal<'chat' | 'viewings'>(
    'chat'
  );

  readonly myViewings = signal<CustomerViewing[]>([]);
  readonly loadingViewings = signal(false);
  readonly viewingsError = signal('');

  private viewingLoadVersion = 0;

  constructor(
    private readonly http: HttpClient
  ) {}

  // ==========================================
  // APPLICATION STARTUP
  // ==========================================

  ngOnInit(): void {
    console.info('[Anvaro AI] Application initialised');
    this.restoreSession();
  }

  private requestOptions() {
    return {
      headers: this.headers,
      withCredentials: true
    };
  }

  // ==========================================
  // HTTP ERROR HANDLING
  // ==========================================

  private describeError(error: HttpErrorResponse): string {
    if (error.status === 0) {
      return 'Unable to connect to Anvaro AI. Please check the servers.';
    }

    if (error.status === 429) {
      return 'Too many requests. Please try again later.';
    }

    const detail = error.error?.detail;

    if (typeof detail === 'string') {
      return detail;
    }

    if (Array.isArray(detail)) {
      return detail
        .map((item: { msg?: string }) =>
          item.msg || 'Invalid input'
        )
        .join('. ');
    }

    switch (error.status) {
      case 401:
        return 'Your session has expired. Please sign in again.';
      case 403:
        return 'Access denied.';
      case 404:
        return 'The requested record was not found.';
      case 409:
        return 'This request could not be completed.';
      case 422:
        return 'Please check the information submitted.';
      case 500:
        return 'A server error occurred. Please try again.';
      case 503:
        return 'Anvaro AI is temporarily unavailable.';
      default:
        return `Request failed (${error.status}). Please try again.`;
    }
  }

  // ==========================================
  // RESTORE CUSTOMER SESSION
  // ==========================================

  restoreSession(): void {
    this.checkingSession.set(true);

    this.http.get<CurrentCustomer>(
      `${this.api}/me`,
      this.requestOptions()
    ).pipe(
      finalize(() => this.checkingSession.set(false))
    ).subscribe({
      next: (result: CurrentCustomer) => {
        if (!result.authenticated || !result.customer_id) {
          this.handleExpiredSession();
          return;
        }

        this.customerId.set(result.customer_id);
        this.authenticated.set(true);

        console.info('[Anvaro AI] Customer session restored');

        this.beginChat();
        this.loadMyViewings();
      },

      error: (error: HttpErrorResponse) => {
        console.info(
          '[Anvaro AI] No active customer session',
          error.status
        );

        this.handleExpiredSession();
      }
    });
  }

  // ==========================================
  // LOGIN AND REGISTRATION
  // ==========================================

  switchMode(): void {
    this.error.set('');
    this.notice.set('');

    this.mode.set(
      this.mode() === 'login'
        ? 'register'
        : 'login'
    );
  }

  submitAuth(): void {
    if (this.busy()) {
      return;
    }

    this.error.set('');
    this.notice.set('');

    const email = this.email.trim();
    const password = this.password;

    if (!email || !password) {
      this.error.set(
        'Please enter your email and password.'
      );
      return;
    }

    if (
      this.mode() === 'register' &&
      (password.length < 12 || password.length > 128)
    ) {
      this.error.set(
        'Password must contain 12–128 characters.'
      );
      return;
    }

    this.busy.set(true);

    if (this.mode() === 'register') {
      this.http.post<AuthResponse>(
        `${this.api}/register`,
        { email, password },
        this.requestOptions()
      ).pipe(
        finalize(() => this.busy.set(false))
      ).subscribe({
        next: () => {
          this.mode.set('login');
          this.password = '';
          this.notice.set(
            'Account created successfully. Please sign in.'
          );
        },

        error: (error: HttpErrorResponse) => {
          this.error.set(this.describeError(error));
        }
      });

      return;
    }

    this.http.post<AuthResponse>(
      `${this.api}/login`,
      { email, password },
      this.requestOptions()
    ).pipe(
      finalize(() => this.busy.set(false))
    ).subscribe({
      next: (result: AuthResponse) => {
        this.customerId.set(result.customer_id);
        this.authenticated.set(true);
        this.password = '';

        console.info('[Anvaro AI] Login successful');

        this.beginChat();
        this.loadMyViewings();
      },

      error: (error: HttpErrorResponse) => {
        this.error.set(this.describeError(error));
      }
    });
  }

  // ==========================================
  // CHAT INITIALISATION AND NAVIGATION
  // ==========================================

  beginChat(): void {
    this.error.set('');
    this.viewingNotice.set('');
    this.sessionId.set(null);

    this.messages.set([
      {
        role: 'assistant',
        content:
          'Hello! I’m your AI estate agent. ' +
          'Tell me your preferred location, ' +
          'budget and number of bedrooms, ' +
          'and I’ll help you explore available properties.'
      }
    ]);

    if (this.authenticated()) {
      this.loadProperties();
    }
  }

  newChat(): void {
    this.workspace.set('chat');
    this.beginChat();
  }

  openChat(): void {
    this.workspace.set('chat');
  }

  openMyViewings(): void {
    if (!this.authenticated()) {
      return;
    }

    this.workspace.set('viewings');
    this.loadMyViewings();
  }

  // ==========================================
  // CUSTOMER VIEWING HISTORY
  // ==========================================

  loadMyViewings(): void {
    if (!this.authenticated()) {
      return;
    }

    const version = ++this.viewingLoadVersion;
    const customerAtRequest = this.customerId();

    this.loadingViewings.set(true);
    this.viewingsError.set('');

    this.http.get<MyViewingsResponse>(
      `${this.api}/my-viewings`,
      this.requestOptions()
    ).pipe(
      finalize(() => {
        if (version === this.viewingLoadVersion) {
          this.loadingViewings.set(false);
        }
      })
    ).subscribe({
      next: (result: MyViewingsResponse) => {
        if (
          version !== this.viewingLoadVersion ||
          !this.authenticated() ||
          this.customerId() !== customerAtRequest
        ) {
          return;
        }

        this.myViewings.set(
          Array.isArray(result.viewings)
            ? result.viewings
            : []
        );
      },

      error: (error: HttpErrorResponse) => {
        if (version !== this.viewingLoadVersion) {
          return;
        }

        this.myViewings.set([]);

        if (error.status === 401) {
          this.handleExpiredSession();
          return;
        }

        this.viewingsError.set(
          this.describeError(error)
        );
      }
    });
  }

  viewingStatusLabel(viewing: CustomerViewing): string {
    switch (viewing.display_status) {
      case 'confirmed':
        return 'Confirmed';
      case 'rescheduled':
        return 'Rescheduled';
      case 'cancelled':
        return 'Cancelled';
      default:
        return 'Awaiting confirmation';
    }
  }

  viewingDateLabel(viewing: CustomerViewing): string {
    if (
      !viewing.appointment_date ||
      !viewing.appointment_time
    ) {
      return 'The agency has not confirmed a date and time.';
    }

    const parts = viewing.appointment_date.split('-');

    const formatted =
      parts.length === 3
        ? `${parts[2]}/${parts[1]}/${parts[0]}`
        : viewing.appointment_date;

    // API dates and times are already Europe/London local time.
    return (
      `${formatted} at ${viewing.appointment_time} (UK time)`
    );
  }

  // ==========================================
  // PROPERTY LISTINGS
  // ==========================================

  loadProperties(): void {
    if (!this.authenticated() || this.loadingProperties()) {
      return;
    }

    this.loadingProperties.set(true);
    this.propertyError.set('');

    this.http.get<PropertyResults>(
      `${this.api}/properties`,
      this.requestOptions()
    ).pipe(
      finalize(() => this.loadingProperties.set(false))
    ).subscribe({
      next: (result: PropertyResults) => {
        if (!result || !Array.isArray(result.properties)) {
          this.properties.set([]);
          this.propertyError.set(
            'Unexpected property API response.'
          );
          return;
        }

        this.properties.set(result.properties);

        console.info(
          '[Anvaro AI] Property count:',
          result.properties.length
        );
      },

      error: (error: HttpErrorResponse) => {
        this.properties.set([]);

        if (error.status === 401) {
          this.handleExpiredSession();
          return;
        }

        this.propertyError.set(
          this.describeError(error)
        );
      }
    });
  }

  propertyLocation(property: PropertyListing): string {
    return (
      property.location ||
      property.area ||
      property.address ||
      'Location not specified'
    );
  }

  propertyType(property: PropertyListing): string {
    return (
      property.property_type ||
      property.type ||
      'Property'
    );
  }

  propertyPrice(property: PropertyListing): string {
    const raw =
      property.rent_pcm ??
      property.price_pcm ??
      property.price;

    if (raw === undefined || raw === null || raw === '') {
      return 'Price on enquiry';
    }

    const numeric = Number(
      String(raw).replace(/[£,\s]/g, '')
    );

    if (!Number.isFinite(numeric)) {
      return 'Price on enquiry';
    }

    return '£' + numeric.toLocaleString('en-GB');
  }

  propertyFeatures(property: PropertyListing): string {
    if (Array.isArray(property.features)) {
      return property.features.join(' · ');
    }

    return typeof property.features === 'string'
      ? property.features
      : '';
  }

  propertyImage(property: PropertyListing): string | null {
    const image =
      property.image_url ||
      property.photo_url;

    if (!image) {
      return null;
    }

    if (
      image.startsWith('https://') ||
      image.startsWith('/assets/')
    ) {
      return image;
    }

    return null;
  }

  enquireAboutProperty(property: PropertyListing): void {
    this.sendSuggestion(
      `Tell me more about property ${property.property_id}.`
    );
  }

  // ==========================================
  // REQUEST A PROPERTY VIEWING
  // ==========================================

  requestViewing(property: PropertyListing): void {
    if (
      !this.authenticated() ||
      this.requestingViewing()
    ) {
      return;
    }

    this.error.set('');
    this.viewingNotice.set('');
    this.requestingViewing.set(true);

    this.http.post<ViewingRequestResponse>(
      `${this.api}/viewing-requests`,
      { property_id: property.property_id },
      this.requestOptions()
    ).pipe(
      finalize(() => this.requestingViewing.set(false))
    ).subscribe({
      next: (result: ViewingRequestResponse) => {
        if (
          result.status !== 'requested' ||
          !result.request_id
        ) {
          this.error.set(
            'The viewing request could not be confirmed as saved.'
          );
          return;
        }

        this.lastViewingReference.set(result.request_id);

        const confirmation =
          'VIEWING REQUEST RECEIVED\n\n' +
          `Property: ${result.property_id}\n` +
          `Reference: ${result.request_id}\n` +
          'Status: Awaiting agency confirmation\n\n' +
          result.message;

        this.messages.update((items: ChatMessage[]) => [
          ...items,
          {
            role: 'assistant',
            content: confirmation
          }
        ]);

        this.viewingNotice.set(
          `Viewing request ${result.request_id} saved successfully.`
        );

        this.loadMyViewings();

        console.info(
          '[Anvaro AI] Viewing request saved:',
          result.request_id
        );
      },

      error: (error: HttpErrorResponse) => {
        if (error.status === 401) {
          this.handleExpiredSession();
          this.error.set(
            'Your session has expired. Please sign in again.'
          );
          return;
        }

        this.error.set(this.describeError(error));
      }
    });
  }

  // ==========================================
  // AI CHAT
  // ==========================================

  sendSuggestion(text: string): void {
    if (this.sending()) {
      return;
    }

    this.messageInput = text;
    this.sendMessage();
  }

  sendMessage(): void {
    const text = this.messageInput.trim();

    if (
      !text ||
      !this.authenticated() ||
      this.sending()
    ) {
      return;
    }

    this.error.set('');
    this.sending.set(true);
    this.messageInput = '';

    this.messages.update((items: ChatMessage[]) => [
      ...items,
      { role: 'user', content: text }
    ]);

    this.http.post<ChatResponse>(
      `${this.api}/chat`,
      {
        message: text,
        session_id: this.sessionId()
      },
      this.requestOptions()
    ).pipe(
      finalize(() => this.sending.set(false))
    ).subscribe({
      next: (result: ChatResponse) => {
        this.sessionId.set(result.session_id);

        this.messages.update((items: ChatMessage[]) => [
          ...items,
          {
            role: 'assistant',
            content: result.reply
          }
        ]);
      },

      error: (error: HttpErrorResponse) => {
        if (error.status === 401) {
          this.handleExpiredSession();
          this.error.set(
            'Your session has expired. Please sign in again.'
          );
          return;
        }

        this.error.set(this.describeError(error));
      }
    });
  }

  // ==========================================
  // CLEAR CUSTOMER SESSION
  // ==========================================

  private handleExpiredSession(): void {
    this.authenticated.set(false);
    this.customerId.set('');

    this.sessionId.set(null);
    this.messages.set([]);
    this.properties.set([]);

    this.propertyError.set('');
    this.viewingNotice.set('');
    this.lastViewingReference.set('');

    this.viewingLoadVersion++;

    this.workspace.set('chat');
    this.myViewings.set([]);
    this.viewingsError.set('');
    this.loadingViewings.set(false);

    this.mode.set('login');
  }

  // ==========================================
  // LOG OUT
  // ==========================================

  logout(): void {
    if (this.busy()) {
      return;
    }

    this.busy.set(true);
    this.error.set('');

    this.http.post<{ status: string }>(
      `${this.api}/logout`,
      {},
      this.requestOptions()
    ).pipe(
      finalize(() => this.busy.set(false))
    ).subscribe({
      next: () => {
        this.handleExpiredSession();

        this.email = '';
        this.password = '';
        this.messageInput = '';

        this.notice.set(
          'You have signed out successfully.'
        );
      },

      error: (error: HttpErrorResponse) => {
        this.error.set(this.describeError(error));
      }
    });
  }
}
