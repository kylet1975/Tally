from django import forms
from django.contrib.auth.forms import AuthenticationForm
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError

from .models import User


class EmailAuthenticationForm(AuthenticationForm):
    """
    Django's AuthenticationForm uses `username`; override the label and the
    widget to say "email" everywhere the user sees it.
    """
    username = forms.EmailField(
        label="Email",
        widget=forms.EmailInput(attrs={
            "autocomplete": "email",
            "autofocus": True,
            "placeholder": "you@example.com",
        }),
    )
    password = forms.CharField(
        label="Password",
        strip=False,
        widget=forms.PasswordInput(attrs={
            "autocomplete": "current-password",
            "placeholder": "••••••••",
        }),
    )

    error_messages = {
        "invalid_login": "Email or password is incorrect.",
        "inactive": "This account is inactive.",
    }


class SignUpForm(forms.ModelForm):
    """
    Create a User with a validated password. We don't use Django's
    UserCreationForm because it's built around `username`; this is simpler.
    """
    password = forms.CharField(
        label="Password",
        strip=False,
        widget=forms.PasswordInput(attrs={
            "autocomplete": "new-password",
            "placeholder": "At least 8 characters",
        }),
        help_text="At least 8 characters.",
    )

    class Meta:
        model = User
        fields = ("email",)
        widgets = {
            "email": forms.EmailInput(attrs={
                "autocomplete": "email",
                "autofocus": True,
                "placeholder": "you@example.com",
            }),
        }

    def clean_email(self):
        email = self.cleaned_data["email"].lower().strip()
        if User.objects.filter(email__iexact=email).exists():
            raise ValidationError("An account with that email already exists.")
        return email

    def clean_password(self):
        password = self.cleaned_data["password"]
        # Validate password against the Django validators configured in settings.
        # We pass a tentative user so UserAttributeSimilarityValidator can
        # compare the password to the email.
        tentative = User(email=self.cleaned_data.get("email", ""))
        validate_password(password, user=tentative)
        return password

    def save(self, commit=True):
        user = super().save(commit=False)
        user.set_password(self.cleaned_data["password"])
        if commit:
            user.save()
        return user
