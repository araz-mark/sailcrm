"""
Email service for Agentic CRM for Ecommerce Portal.
Handles async email sending via SMTP with retry logic and error handling.
"""

import asyncio
from typing import Optional, Dict, Any, List
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from email.utils import formataddr
import aiosmtplib
from tenacity import (
    retry,
    stop_after_attempt,
    wait_exponential,
    retry_if_exception_type,
    RetryError
)

from backend.libs.common.config import get_config
from backend.libs.common.logging import get_logger
from backend.libs.common.exceptions import (
    ExternalAPIException,
    ConfigurationException,
    ErrorCode
)

logger = get_logger(__name__)


class EmailException(ExternalAPIException):
    """Base exception for email-related errors."""
    
    def __init__(self, message: str, **kwargs):
        super().__init__(message, service="email", **kwargs)


class EmailConnectionException(EmailException):
    """Email connection-related exceptions."""
    pass


class EmailAuthenticationException(EmailException):
    """Email authentication-related exceptions."""
    pass


class EmailValidationException(EmailException):
    """Email validation-related exceptions."""
    pass


class EmailService:
    """Email service for sending emails via SMTP."""
    
    def __init__(self, config=None):
        """
        Initialize email service.
        
        Args:
            config: Optional config object. If None, uses global config.
        """
        self.config = config or get_config()
        self.email_config = self.config.email
        
        # Validate email configuration
        self._validate_config()
        
        logger.info(
            f"Email service initialized with provider: {self.email_config.provider}, "
            f"SMTP host: {self.email_config.smtp_host}:{self.email_config.smtp_port}"
        )
    
    def _validate_config(self) -> None:
        """Validate email configuration."""
        if not self.email_config.smtp_host:
            raise ConfigurationException(
                "SMTP host is required",
                config_key="EMAIL_SMTP_HOST"
            )
        
        if not self.email_config.smtp_user:
            raise ConfigurationException(
                "SMTP user is required",
                config_key="EMAIL_SMTP_USER"
            )
        
        if not self.email_config.smtp_password:
            raise ConfigurationException(
                "SMTP password is required",
                config_key="EMAIL_SMTP_PASSWORD"
            )
        
        if not self.email_config.smtp_from_email:
            raise ConfigurationException(
                "From email is required",
                config_key="EMAIL_SMTP_FROM_EMAIL"
            )
    
    async def _create_smtp_connection(self) -> aiosmtplib.SMTP:
        """
        Create and return an async SMTP connection.
        
        Returns:
            aiosmtplib.SMTP: Connected SMTP client
            
        Raises:
            EmailConnectionException: If connection fails
        """
        try:
            # Use SMTP_SSL for direct SSL connections, SMTP for TLS (STARTTLS)
            if self.email_config.smtp_use_ssl:
                # Direct SSL connection (e.g., port 465)
                smtp = aiosmtplib.SMTP_SSL(
                    hostname=self.email_config.smtp_host,
                    port=self.email_config.smtp_port,
                    timeout=self.email_config.smtp_timeout
                )
                await smtp.connect()
            else:
                # Regular SMTP connection (will use STARTTLS if smtp_use_tls is True)
                smtp = aiosmtplib.SMTP(
                    hostname=self.email_config.smtp_host,
                    port=self.email_config.smtp_port,
                    timeout=self.email_config.smtp_timeout
                )
                await smtp.connect()
                
                # Start TLS if requested (for non-SSL connections)
                if self.email_config.smtp_use_tls:
                    try:
                        await smtp.starttls()
                    except aiosmtplib.SMTPException as tls_error:
                        # If TLS is already active, that's fine - continue
                        error_msg = str(tls_error)
                        if "already using TLS" in error_msg or "Connection already using TLS" in error_msg:
                            logger.debug("TLS already active on connection, skipping starttls()")
                        else:
                            # Re-raise if it's a different TLS error
                            raise
            
            # Authenticate if credentials are provided
            if self.email_config.smtp_user and self.email_config.smtp_password:
                await smtp.login(
                    self.email_config.smtp_user,
                    self.email_config.smtp_password
                )
            
            return smtp
            
        except aiosmtplib.SMTPConnectError as e:
            logger.error(f"Failed to connect to SMTP server: {str(e)}")
            raise EmailConnectionException(
                f"Failed to connect to SMTP server: {str(e)}"
            )
        except aiosmtplib.SMTPAuthenticationError as e:
            logger.error(f"SMTP authentication failed: {str(e)}")
            raise EmailAuthenticationException(
                f"SMTP authentication failed: {str(e)}"
            )
        except Exception as e:
            logger.error(f"Unexpected SMTP error: {str(e)}", exc_info=True)
            raise EmailConnectionException(
                f"Unexpected SMTP error: {str(e)}"
            )
    
    async def _send_email_raw(
        self,
        to_email: str,
        subject: str,
        html_body: str,
        text_body: Optional[str] = None,
        from_email: Optional[str] = None,
        from_name: Optional[str] = None
    ) -> bool:
        """
        Send email via SMTP (low-level method).
        
        Args:
            to_email: Recipient email address
            subject: Email subject
            html_body: HTML email body
            text_body: Plain text email body (optional, auto-generated if not provided)
            from_email: From email address (optional, uses config default)
            from_name: From name (optional, uses config default)
            
        Returns:
            bool: True if email sent successfully
            
        Raises:
            EmailException: If email sending fails
        """
        from_email = from_email or self.email_config.smtp_from_email
        from_name = from_name or self.email_config.smtp_from_name
        
        # Create message
        message = MIMEMultipart('alternative')
        message['Subject'] = subject
        message['From'] = formataddr((from_name, from_email))
        message['To'] = to_email
        
        # Add plain text part (auto-generate from HTML if not provided)
        if not text_body:
            # Simple HTML to text conversion (remove tags)
            import re
            text_body = re.sub(r'<[^>]+>', '', html_body)
            text_body = text_body.strip()
        
        text_part = MIMEText(text_body, 'plain', 'utf-8')
        message.attach(text_part)
        
        # Add HTML part
        html_part = MIMEText(html_body, 'html', 'utf-8')
        message.attach(html_part)
        
        # Send email with retry logic
        @retry(
            stop=stop_after_attempt(self.email_config.retry_attempts),
            wait=wait_exponential(multiplier=1, min=2, max=10),
            retry=retry_if_exception_type((EmailConnectionException, aiosmtplib.SMTPException)),
            reraise=True
        )
        async def _send_with_retry():
            smtp = None
            try:
                smtp = await self._create_smtp_connection()
                await smtp.send_message(message)
                logger.info(f"Email sent successfully to {to_email}")
                return True
            except (EmailConnectionException, EmailAuthenticationException):
                # These should be retried
                raise
            except aiosmtplib.SMTPRecipientsRefused as e:
                # Invalid recipient - don't retry
                logger.error(f"Invalid recipient email: {to_email} - {str(e)}")
                raise EmailValidationException(
                    f"Invalid recipient email: {to_email}"
                )
            except aiosmtplib.SMTPDataError as e:
                # Data error - don't retry
                logger.error(f"SMTP data error: {str(e)}")
                raise EmailException(f"SMTP data error: {str(e)}")
            except Exception as e:
                logger.error(f"Unexpected error sending email: {str(e)}", exc_info=True)
                raise EmailException(f"Failed to send email: {str(e)}")
            finally:
                if smtp:
                    try:
                        await smtp.quit()
                    except Exception:
                        pass  # Ignore errors on quit
        
        try:
            return await _send_with_retry()
        except RetryError as e:
            logger.error(
                f"Failed to send email after {self.email_config.retry_attempts} attempts: {str(e)}"
            )
            raise EmailException(
                f"Failed to send email after {self.email_config.retry_attempts} attempts"
            )
    
    async def send_password_reset_email(
        self,
        email: str,
        reset_link: str,
        tenant_id: str,
        expiry_minutes: int = 60
    ) -> bool:
        """
        Send password reset email.
        
        Args:
            email: Recipient email address
            reset_link: Password reset link with token
            tenant_id: Tenant identifier (for logging)
            expiry_minutes: Token expiry time in minutes (default: 60)
            
        Returns:
            bool: True if email sent successfully
            
        Raises:
            EmailException: If email sending fails
        """
        try:
            # Generate email content
            subject = "Reset Your Password - Agentic CRM for Ecommerce Portal"
            
            # Calculate expiry time in hours and minutes for better readability
            hours = expiry_minutes // 60
            minutes = expiry_minutes % 60
            if hours > 0 and minutes > 0:
                expiry_text = f"{hours} hour{'s' if hours > 1 else ''} and {minutes} minute{'s' if minutes > 1 else ''}"
            elif hours > 0:
                expiry_text = f"{hours} hour{'s' if hours > 1 else ''}"
            else:
                expiry_text = f"{minutes} minute{'s' if minutes > 1 else ''}"
            
            # HTML email body with platform branding
            html_body = f"""
            <!DOCTYPE html>
            <html lang="en">
            <head>
                <meta charset="UTF-8">
                <meta name="viewport" content="width=device-width, initial-scale=1.0">
                <meta http-equiv="X-UA-Compatible" content="IE=edge">
                <title>Password Reset - Agentic CRM for Ecommerce Portal</title>
            </head>
            <body style="margin: 0; padding: 0; font-family: 'Outfit', -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif; background-color: #f9fafb; line-height: 1.6;">
                <table role="presentation" cellspacing="0" cellpadding="0" border="0" width="100%" style="background-color: #f9fafb;">
                    <tr>
                        <td align="center" style="padding: 40px 20px;">
                            <table role="presentation" cellspacing="0" cellpadding="0" border="0" width="600" style="max-width: 600px; background-color: #ffffff; border-radius: 12px; box-shadow: 0px 4px 8px -2px rgba(16, 24, 40, 0.1), 0px 2px 4px -2px rgba(16, 24, 40, 0.06);">
                                <!-- Header with Branding -->
                                <tr>
                                    <td style="padding: 40px 40px 30px; text-align: center; background: linear-gradient(135deg, #7a9632 0%, #aad346 100%); border-radius: 12px 12px 0 0;">
                                        <h1 style="margin: 0; color: #ffffff; font-size: 28px; font-weight: 600; letter-spacing: -0.5px;">
                                            Agentic CRM for Ecommerce Portal
                                        </h1>
                                    </td>
                                </tr>
                                
                                <!-- Main Content -->
                                <tr>
                                    <td style="padding: 40px 40px 30px;">
                                        <h2 style="margin: 0 0 20px; color: #101828; font-size: 24px; font-weight: 600;">
                                            Password Reset Request
                                        </h2>
                                        
                                        <p style="margin: 0 0 20px; color: #475467; font-size: 16px;">
                                            Hello,
                                        </p>
                                        
                                        <p style="margin: 0 0 30px; color: #475467; font-size: 16px;">
                                            We received a request to reset your password for your <strong>Agentic CRM for Ecommerce Portal</strong> account. Click the button below to create a new password.
                                        </p>
                                        
                                        <!-- Reset Button -->
                                        <table role="presentation" cellspacing="0" cellpadding="0" border="0" width="100%">
                                            <tr>
                                                <td align="center" style="padding: 0 0 30px;">
                                                    <a href="{reset_link}" 
                                                       style="display: inline-block; background-color: #aad346; color: #ffffff; text-decoration: none; padding: 14px 32px; border-radius: 8px; font-weight: 600; font-size: 16px; letter-spacing: 0.3px; box-shadow: 0px 1px 3px 0px rgba(122, 150, 50, 0.3);">
                                                        Reset Password
                                                    </a>
                                                </td>
                                            </tr>
                                        </table>
                                        
                                        <!-- Alternative Link -->
                                        <p style="margin: 0 0 10px; color: #667085; font-size: 14px;">
                                            Or copy and paste this link into your browser:
                                        </p>
                                        <p style="margin: 0 0 30px; word-break: break-all; color: #7a9632; background-color: #f7fce8; padding: 12px 16px; border-radius: 6px; font-size: 13px; font-family: 'Courier New', monospace; border-left: 3px solid #aad346;">
                                            {reset_link}
                                        </p>
                                        
                                        <!-- Expiry Notice -->
                                        <div style="background-color: #fff6ed; border-left: 4px solid #fb6514; padding: 16px; border-radius: 6px; margin-bottom: 30px;">
                                            <p style="margin: 0; color: #7e2410; font-size: 14px; font-weight: 600;">
                                                ⏰ This link will expire in <strong>{expiry_text}</strong>.
                                            </p>
                                        </div>
                                        
                                        <!-- Security Notice -->
                                        <div style="background-color: #fef3f2; border-left: 4px solid #f04438; padding: 16px; border-radius: 6px; margin-bottom: 30px;">
                                            <p style="margin: 0 0 12px; color: #7a271a; font-size: 14px; font-weight: 600;">
                                                🔒 Security Notice:
                                            </p>
                                            <ul style="margin: 0; padding-left: 20px; color: #7a271a; font-size: 14px; line-height: 1.8;">
                                                <li>If you didn't request this password reset, please ignore this email.</li>
                                                <li>Your password will not be changed until you click the link above.</li>
                                                <li>Never share this link with anyone.</li>
                                                <li>For security, this link can only be used once.</li>
                                            </ul>
                                        </div>
                                        
                                        <p style="margin: 0; color: #667085; font-size: 14px;">
                                            If you continue to have problems, please contact your administrator.
                                        </p>
                                    </td>
                                </tr>
                                
                                <!-- Footer -->
                                <tr>
                                    <td style="padding: 30px 40px; background-color: #f9fafb; border-top: 1px solid #e4e7ec; border-radius: 0 0 12px 12px; text-align: center;">
                                        <p style="margin: 0 0 8px; color: #98a2b3; font-size: 12px;">
                                            This is an automated email. Please do not reply to this message.
                                        </p>
                                        <p style="margin: 0; color: #98a2b3; font-size: 12px;">
                                            © {tenant_id} - Agentic CRM for Ecommerce Portal
                                        </p>
                                    </td>
                                </tr>
                            </table>
                        </td>
                    </tr>
                </table>
            </body>
            </html>
            """
            
            # Plain text version (improved formatting)
            text_body = f"""
Agentic CRM for Ecommerce Portal - Password Reset Request

Hello,

We received a request to reset your password for your Agentic CRM for Ecommerce Portal account.

To reset your password, click the link below or copy and paste it into your browser:

{reset_link}

IMPORTANT: This link will expire in {expiry_text}.

SECURITY NOTICE:
- If you didn't request this password reset, please ignore this email.
- Your password will not be changed until you click the link above.
- Never share this link with anyone.
- For security, this link can only be used once.

If you continue to have problems, please contact your administrator.

---
This is an automated email. Please do not reply to this message.

© {tenant_id} - Agentic CRM for Ecommerce Portal
            """
            
            # Send email
            success = await self._send_email_raw(
                to_email=email,
                subject=subject,
                html_body=html_body,
                text_body=text_body
            )
            
            if success:
                logger.info(
                    f"Password reset email sent successfully to {email} (tenant: {tenant_id})"
                )
            
            return success
            
        except EmailException:
            raise
        except Exception as e:
            logger.error(
                f"Unexpected error sending password reset email: {str(e)}",
                exc_info=True
            )
            raise EmailException(
                f"Failed to send password reset email: {str(e)}"
            )

    async def send_email_verification(
        self,
        email: str,
        verification_link: str,
        tenant_id: str,
        expiry_minutes: int = 1440
    ) -> bool:
        """
        Send email verification link to new admin account.

        Args:
            email: Recipient email address
            verification_link: Full URL to verify email (includes token)
            tenant_id: Tenant identifier (for logging)
            expiry_minutes: Token expiry time in minutes (default: 1440 = 24 hours)

        Returns:
            bool: True if email sent successfully

        Raises:
            EmailException: If email sending fails
        """
        try:
            subject = "Verify your email — StrixSol"

            hours = expiry_minutes // 60
            minutes = expiry_minutes % 60
            if hours > 0 and minutes > 0:
                expiry_text = f"{hours} hour{'s' if hours > 1 else ''} and {minutes} minute{'s' if minutes > 1 else ''}"
            elif hours > 0:
                expiry_text = f"{hours} hour{'s' if hours > 1 else ''}"
            else:
                expiry_text = f"{minutes} minute{'s' if minutes > 1 else ''}"

            html_body = f"""
            <!DOCTYPE html>
            <html lang="en">
            <head>
                <meta charset="UTF-8">
                <meta name="viewport" content="width=device-width, initial-scale=1.0">
                <title>Verify Email - StrixSol</title>
            </head>
            <body style="margin: 0; padding: 0; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Arial, sans-serif; background-color: #f9fafb; line-height: 1.6;">
                <table role="presentation" cellspacing="0" cellpadding="0" border="0" width="100%" style="background-color: #f9fafb;">
                    <tr>
                        <td align="center" style="padding: 40px 20px;">
                            <table role="presentation" cellspacing="0" cellpadding="0" border="0" width="600" style="max-width: 600px; background-color: #ffffff; border-radius: 12px; box-shadow: 0px 4px 8px -2px rgba(16, 24, 40, 0.1);">
                                <tr>
                                    <td style="padding: 40px 40px 30px; text-align: center; background: linear-gradient(135deg, #0066cc 0%, #0080ff 100%); border-radius: 12px 12px 0 0;">
                                        <h1 style="margin: 0; color: #ffffff; font-size: 28px; font-weight: 600; line-height: 1.25; letter-spacing: -0.5px;">
                                            Automate Lead Management with AI
                                        </h1>
                                    </td>
                                </tr>
                                <tr>
                                    <td style="padding: 40px 40px 30px;">
                                        <h2 style="margin: 0 0 20px; color: #101828; font-size: 24px; font-weight: 600;">
                                            Verify Your Email Address
                                        </h2>
                                        <p style="margin: 0 0 20px; color: #475467; font-size: 16px;">
                                            Hello,
                                        </p>
                                        <p style="margin: 0 0 30px; color: #475467; font-size: 16px;">
                                            Thank you for creating your account. Please verify your email address by clicking the button below to activate your admin account and complete the registration.
                                        </p>
                                        <table role="presentation" cellspacing="0" cellpadding="0" border="0" width="100%">
                                            <tr>
                                                <td align="center" style="padding: 0 0 30px;">
                                                    <a href="{verification_link}"
                                                       style="display: inline-block; background-color: #0080ff; color: #ffffff; text-decoration: none; padding: 14px 32px; border-radius: 8px; font-weight: 600; font-size: 16px;">
                                                        Verify Email Address
                                                    </a>
                                                </td>
                                            </tr>
                                        </table>
                                        <p style="margin: 0 0 10px; color: #667085; font-size: 14px;">
                                            Or copy and paste this link into your browser:
                                        </p>
                                        <p style="margin: 0 0 30px; word-break: break-all; color: #0080ff; background-color: #e6f4ff; padding: 12px 16px; border-radius: 6px; font-size: 13px;">
                                            {verification_link}
                                        </p>
                                        <div style="background-color: #fff6ed; border-left: 4px solid #fb6514; padding: 16px; border-radius: 6px;">
                                            <p style="margin: 0; color: #7e2410; font-size: 14px; font-weight: 600;">
                                                This link will expire in <strong>{expiry_text}</strong>.
                                            </p>
                                        </div>
                                        <p style="margin: 20px 0 0; color: #667085; font-size: 14px;">
                                            If you did not create this account, please ignore this email.
                                        </p>
                                    </td>
                                </tr>
                                <tr>
                                    <td style="padding: 30px 40px; background-color: #f9fafb; border-top: 1px solid #e4e7ec; border-radius: 0 0 12px 12px; text-align: center;">
                                        <p style="margin: 0; color: #98a2b3; font-size: 12px;">
                                            This is an automated email. Please do not reply.
                                        </p>
                                    </td>
                                </tr>
                            </table>
                        </td>
                    </tr>
                </table>
            </body>
            </html>
            """

            text_body = f"""
Verify Email - StrixSol

Hello,

Thank you for creating your account. Please verify your email address by clicking the link below to activate your admin account:

{verification_link}

This link will expire in {expiry_text}.

If you did not create this account, please ignore this email.

---
This is an automated email. Please do not reply.
            """

            success = await self._send_email_raw(
                to_email=email,
                subject=subject,
                html_body=html_body,
                text_body=text_body
            )

            if success:
                logger.info(
                    f"Email verification sent successfully to {email} (tenant: {tenant_id})"
                )

            return success

        except EmailException:
            raise
        except Exception as e:
            logger.error(
                f"Unexpected error sending verification email: {str(e)}",
                exc_info=True
            )
            raise EmailException(
                f"Failed to send verification email: {str(e)}"
            )


# Global email service instance
_email_service: Optional[EmailService] = None


def get_email_service(config=None) -> EmailService:
    """
    Get the global email service instance.
    
    Args:
        config: Optional config object. If None, uses global config.
        
    Returns:
        EmailService: Email service instance
    """
    global _email_service
    if _email_service is None:
        _email_service = EmailService(config)
    return _email_service

