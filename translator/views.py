import json
import logging
import secrets

from django.contrib import messages
from django.contrib.auth import login as auth_login, logout as auth_logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.contrib.auth.views import LoginView, PasswordChangeView
from django.contrib.messages.views import SuccessMessageMixin
from django.core.cache import cache
from django.db.models import F
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse_lazy
from django.views.decorators.http import require_http_methods, require_POST

from .forms import LoginForm, SignupForm
from .guests import GUEST_LIMIT_PER_HOUR, GUEST_PREFIX, GUEST_SESSION_AGE, is_guest
from .models import LearnedSign
from .signs import SIGN_IDS


def _learned(user):
    return list(LearnedSign.objects.filter(user=user).values_list("sign_id", flat=True)) if user.is_authenticated else []


MODEL_BACKEND = "django.contrib.auth.backends.ModelBackend"


class SignInView(LoginView):
    template_name = "translator/login.html"
    authentication_form = LoginForm
    redirect_authenticated_user = False     # the login page is ALWAYS shown first, even when already signed in

    def form_valid(self, form):
        response = super().form_valid(form)
        self.request.session.set_expiry(None)      # drop the 7-day guest session limit
        return response


@require_POST
def guest_login(request):
    """One-tap guest sign-in: creates a throw-away account so progress is saved without a password."""
    if request.user.is_authenticated:
        if is_guest(request.user):
            return redirect("home")         # already a guest: just continue
        auth_logout(request)                # signed in with a real account: switch to a fresh guest session
    key = f"guest-create:{request.META.get('REMOTE_ADDR', '?')}"
    cache.add(key, 0, 3600)
    try:
        started = cache.incr(key)
    except ValueError:
        started = 1
    if started > GUEST_LIMIT_PER_HOUR:
        messages.error(request, "Too many guest sessions from this network. Please try again later.")
        return redirect("login")
    for _ in range(5):
        name = GUEST_PREFIX + secrets.token_hex(4)
        if not User.objects.filter(username=name).exists():
            break
    user = User(username=name, first_name="Guest")
    user.set_unusable_password()
    user.save()
    auth_login(request, user, backend=MODEL_BACKEND)
    request.session.set_expiry(GUEST_SESSION_AGE)
    messages.success(request, "Signed in as a guest. Create an account any time to keep your progress.")
    return redirect("home")


def signup(request):
    guest = is_guest(request.user)
    if request.user.is_authenticated and not guest:
        return redirect("home")
    # a guest upgrades the SAME user, so learned signs are kept
    form = SignupForm(request.POST or None, instance=User.objects.get(pk=request.user.pk) if guest else None, initial={"username": ""} if guest else None)
    if request.method == "POST" and form.is_valid():
        user = form.save(commit=False)
        if guest and user.first_name == "Guest":
            user.first_name = ""
        user.save()
        auth_login(request, user, backend=MODEL_BACKEND)
        request.session.set_expiry(None)
        messages.success(request, "Account created. Your progress was kept." if guest else "Account created. Welcome!")
        return redirect("home")
    return render(request, "translator/signup.html", {"form": form})


def entry(request):
    """http://127.0.0.1:8000/ always opens the login page (Login + Guest login), whether or not someone is signed in."""
    return redirect("login")


@login_required
def home(request):
    return render(request, "translator/home.html")


@login_required
def practice(request):
    return render(request, "translator/practice.html", {"learned": _learned(request.user)})


@login_required
def collect(request):
    """Hidden page (not in the menu) for recording real landmark samples to retrain the model."""
    return render(request, "translator/collect.html")


@login_required
def dictionary(request):
    return render(request, "translator/dictionary.html")


@login_required
def account(request):
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "name":
            request.user.first_name = request.POST.get("name", "").strip()[:30]
            request.user.save(update_fields=["first_name"])
            messages.success(request, "Name saved.")
        elif action == "reset":
            LearnedSign.objects.filter(user=request.user).delete()
            messages.success(request, "Progress reset.")
        return redirect("account")
    learned = _learned(request.user)
    return render(request, "translator/account.html", {"learned": learned, "learned_count": len(learned), "sign_count": len(SIGN_IDS)})


class ChangePassword(SuccessMessageMixin, PasswordChangeView):
    template_name = "translator/password_change.html"

    def dispatch(self, request, *args, **kwargs):
        if is_guest(request.user):      # guests have no password yet: send them to create an account
            return redirect("signup")
        return super().dispatch(request, *args, **kwargs)

    success_url = reverse_lazy("account")
    success_message = "Password changed."


@require_http_methods(["GET", "POST"])
def api_progress(request):
    """Learning progress only (sign ids). No camera frames or landmarks are ever accepted."""
    if not request.user.is_authenticated:
        return JsonResponse({"error": "login required"}, status=401)
    if request.method == "POST":
        try:
            sign_id = json.loads(request.body or b"{}").get("sign_id")
        except (ValueError, AttributeError):
            return JsonResponse({"error": "bad json"}, status=400)
        if sign_id not in SIGN_IDS:
            return JsonResponse({"error": "unknown sign"}, status=400)
        obj, _ = LearnedSign.objects.get_or_create(user=request.user, sign_id=sign_id)
        LearnedSign.objects.filter(pk=obj.pk).update(correct_count=F("correct_count") + 1)
    return JsonResponse({"learned": _learned(request.user)})


@login_required
@require_POST
def gesture_predict(request):
    """Server-side prediction with the trained 19-sign model (the live camera uses the same model in the browser).
    POST JSON {"hands": [[[x, y] * 21], ...]}  (1-2 hands, pixel coordinates of the mirrored frame)  or  {"features": [84 numbers]}."""
    try:
        from ml.inference import predict_features, predict_hands      # imported here so the site works even if scikit-learn is missing
        payload = json.loads(request.body.decode("utf-8"))
        result = predict_hands(payload["hands"]) if "hands" in payload else predict_features(payload.get("features"))
        return JsonResponse(result)
    except (json.JSONDecodeError, UnicodeDecodeError, TypeError):
        return JsonResponse({"error": "Invalid JSON body."}, status=400)
    except ValueError as exc:
        return JsonResponse({"error": str(exc)}, status=400)
    except Exception:
        logging.getLogger(__name__).exception("gesture_predict failed")
        return JsonResponse({"error": "Model inference failed."}, status=500)
