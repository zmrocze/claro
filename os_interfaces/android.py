"""Android-specific implementations of OS interfaces."""

from __future__ import annotations

import logging
import os
import time as time_module
import random
import threading
from datetime import datetime, time
from pathlib import Path
from typing import Any, Callable, Optional

from android.runnable import run_on_ui_thread  # type: ignore
from jnius import PythonJavaClass, autoclass, cast, java_method  # type: ignore

from .base import (
  ManageKeys,
  NotificationManager,
  ScheduleTimeRange,
  TimerConfig,
  TimerManager,
)

logger = logging.getLogger(__name__)

# --- PyJNIus handles ---
PythonActivity = autoclass("org.kivy.android.PythonActivity")
Intent = autoclass("android.content.Intent")
IntentFilter = autoclass("android.content.IntentFilter")
PendingIntent = autoclass("android.app.PendingIntent")
AlertDialogBuilder = autoclass("android.app.AlertDialog$Builder")
NotificationManagerJava = autoclass("android.app.NotificationManager")
NotificationChannel = autoclass("android.app.NotificationChannel")
BuildVersion = autoclass("android.os.Build$VERSION")
NotificationCompatBuilder = autoclass("androidx.core.app.NotificationCompat$Builder")
NotificationCompat = autoclass("androidx.core.app.NotificationCompat")
AlarmManagerJava = autoclass("android.app.AlarmManager")
Calendar = autoclass("java.util.Calendar")
AndroidRDrawable = autoclass("android.R$drawable")
Context = autoclass("android.content.Context")
EditText = autoclass("android.widget.EditText")
InputType = autoclass("android.text.InputType")
PasswordTransformationMethod = autoclass(
  "android.text.method.PasswordTransformationMethod"
)
JavaString = autoclass("java.lang.String")

CHANNEL_ID = "claro-general"

SERVICE_SCHEDULER = "Scheduler"
SERVICE_NOTIFIER = "Notifier"
ComponentName = autoclass("android.content.ComponentName")


def _context():
  activity = PythonActivity.mActivity
  if activity is not None:
    return activity.getApplicationContext()
  service = autoclass("org.kivy.android.PythonService").mService
  if service is None:
    raise RuntimeError("No Android activity or service available")
  return service.getApplicationContext()


def setup_android_env() -> None:
  """Set CLARO_DOTENV_PATH for Android. Call before importing backend modules."""
  try:
    from android.storage import app_storage_path  # type: ignore

    env_file = Path(app_storage_path()) / "app" / ".env.android"
  except Exception:
    env_file = Path("/data/user/0/org.claro.claro/files/app/.env.android")
  if env_file.exists():
    os.environ["CLARO_DOTENV_PATH"] = str(env_file)


def _android_config_path() -> Path:
  """Return the notification schedule config path on Android."""
  try:
    from android.storage import app_storage_path  # type: ignore

    path = Path(app_storage_path()) / "notification_schedule.yaml"
    if path.exists():
      logger.info("Found config at primary app storage: %s", path)
      return path
  except Exception:
    pass

  # Fallback to absolute paths for all known package names
  packages = [
    "org.claro.claro",
    "org.claro.claro_scheduler",
    "org.claro.claro_notifier",
  ]
  for pkg in packages:
    # Try both files/ and files/app/
    for sub in ["files", "files/app"]:
      path = Path(f"/data/user/0/{pkg}/{sub}/notification_schedule.yaml")
      if path.exists():
        logger.info("Found config at fallback path: %s", path)
        return path

  fallback = Path("/data/user/0/org.claro.claro/files/app/notification_schedule.yaml")
  logger.warning("No config found, using ultimate fallback: %s", fallback)
  return fallback


def _flags(base: int | None = None) -> int:
  flag_immutable = PendingIntent.FLAG_IMMUTABLE
  flag_update = PendingIntent.FLAG_UPDATE_CURRENT
  # Android 12+ requires FLAG_IMMUTABLE or FLAG_MUTABLE
  return (base or 0) | flag_immutable | flag_update


def _ensure_channel(ctx, manager) -> None:
  if BuildVersion.SDK_INT < 26:
    logger.info("Android < 8.0, no notification channel needed")
    return
  try:
    logger.info("Ensuring notification channel '%s' exists", CHANNEL_ID)
    # Use importance HIGH to ensure it shows as a heads-up notification
    channel = NotificationChannel(
      CHANNEL_ID,
      "Claro",
      NotificationManagerJava.IMPORTANCE_HIGH,
    )
    channel.setDescription("General notifications for Claro")
    channel.enableVibration(True)
    channel.enableLights(True)
    manager.createNotificationChannel(channel)
    logger.info("Notification channel '%s' ensured and created", CHANNEL_ID)
  except Exception as e:
    logger.error("CRITICAL: Failed to create notification channel: %s", e)


def _get_service_class(ctx, service_name: str) -> str:
  """Resolve the full service class name for a p4a service."""
  package_name = ctx.getPackageName()
  # p4a service classes are typically [package].Service[Name]
  return f"{package_name}.Service{service_name}"


def _service_intent(ctx, service_name: str, argument: str = "") -> Any:
  """Create an Intent targeting a p4a foreground service."""
  service_class = _get_service_class(ctx, service_name)
  intent = Intent()
  intent.setComponent(ComponentName(ctx.getPackageName(), service_class))

  files_dir = ctx.getFilesDir().getAbsolutePath()
  app_root = JavaString(str(files_dir) + "/app")

  intent.putExtra("androidPrivate", files_dir)
  intent.putExtra("androidArgument", app_root)
  intent.putExtra("serviceEntrypoint", JavaString("service"))
  intent.putExtra("pythonName", JavaString("python"))
  intent.putExtra("pythonHome", app_root)
  intent.putExtra(
    "pythonPath", JavaString(str(app_root) + ":" + str(app_root) + "/lib")
  )
  intent.putExtra("serviceStartAsForeground", JavaString("true"))
  intent.putExtra("pythonServiceArgument", JavaString(argument if argument else ""))
  intent.putExtra("serviceTitle", JavaString("Claro"))
  intent.putExtra("serviceDescription", JavaString("Running scheduled task"))

  if BuildVersion.SDK_INT >= 34:
    # ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC = 1
    intent.putExtra("foregroundServiceType", 1)

  logger.info(f"Created service intent with argument: '{argument}'")
  return intent


def _rand_request_code() -> int:
  return random.randint(10_000, 99_999)


def _millis(dt: datetime) -> int:
  return int(dt.timestamp() * 1000)


def _pick_datetime(timing: datetime | ScheduleTimeRange) -> datetime:
  if isinstance(timing, ScheduleTimeRange):
    span = timing.to_time - timing.from_time
    return timing.from_time + span * random.random()
  return timing


def _encrypted_prefs(ctx, service_name: str):
  MasterKeyBuilder = autoclass("androidx.security.crypto.MasterKey$Builder")
  MasterKeyKeyScheme = autoclass("androidx.security.crypto.MasterKey$KeyScheme")
  EncryptedSharedPreferences = autoclass(
    "androidx.security.crypto.EncryptedSharedPreferences"
  )
  PrefKeyEncryptionScheme = autoclass(
    "androidx.security.crypto.EncryptedSharedPreferences$PrefKeyEncryptionScheme"
  )
  PrefValueEncryptionScheme = autoclass(
    "androidx.security.crypto.EncryptedSharedPreferences$PrefValueEncryptionScheme"
  )
  master_key = MasterKeyBuilder(ctx).setKeyScheme(MasterKeyKeyScheme.AES256_GCM).build()
  return EncryptedSharedPreferences.create(
    ctx,
    service_name,
    master_key,
    PrefKeyEncryptionScheme.AES256_SIV,
    PrefValueEncryptionScheme.AES256_GCM,
  )


class _DialogClickListener(PythonJavaClass):
  __javainterfaces__ = ["android/content/DialogInterface$OnClickListener"]
  __javacontext__ = "app"

  def __init__(self, callback: Callable):
    super().__init__()
    self.callback = callback

  @java_method("(Landroid/content/DialogInterface;I)V")
  def onClick(self, dialog, which):
    self.callback(dialog, which)


class _DialogCancelListener(PythonJavaClass):
  __javainterfaces__ = ["android/content/DialogInterface$OnCancelListener"]
  __javacontext__ = "app"

  def __init__(self, callback: Callable[[], None]):
    super().__init__()
    self.callback = callback

  @java_method("(Landroid/content/DialogInterface;)V")
  def onCancel(self, _dialog):
    self.callback()


class AndroidManageKeys(ManageKeys):
  def __init__(self, service_name: str):
    self.ctx = _context()
    self.service_name = service_name

  def _prefs(self):
    return _encrypted_prefs(self.ctx, self.service_name)

  def get_key(self, key_name: str) -> Optional[str]:
    try:
      value = self._prefs().getString(key_name, None)
      return value if value else None
    except Exception as e:
      logger.warning(
        "Failed to retrieve '%s' from Android secure storage: %s", key_name, e
      )
      return None

  def set_key(self, key_name: str, value: str) -> None:
    try:
      editor = self._prefs().edit()
      editor.putString(key_name, value)
      if not editor.commit():
        raise RuntimeError(f"Failed to store '{key_name}' in Android secure storage")
      logger.info("API key '%s' stored successfully", key_name)
    except Exception as e:
      logger.error("Failed to store API key '%s': %s", key_name, e)
      raise

  def prompt_for_key(
    self,
    key_name: str,
    *,
    description: Optional[str] = None,
    prompt_label: Optional[str] = None,
  ) -> Optional[str]:
    max_retries = 3
    retry_delay = 0.2
    activity = None

    for attempt in range(max_retries):
      activity = PythonActivity.mActivity
      if activity is not None:
        logger.debug("Android activity available on attempt %d", attempt + 1)
        break
      logger.warning(
        "Android activity not available yet (attempt %d/%d), waiting...",
        attempt + 1,
        max_retries,
      )
      time_module.sleep(retry_delay)

    if activity is None:
      logger.error(
        "Cannot prompt for API key: Android activity is not available after %d attempts",
        max_retries,
      )
      return None

    done = threading.Event()
    result: dict[str, Optional[str]] = {"value": None}
    refs: dict[str, Any] = {}

    def finish(value: Optional[str]) -> None:
      result["value"] = value.strip() if value else None
      done.set()

    @run_on_ui_thread
    def show_prompt() -> None:
      try:
        hint_text = JavaString(prompt_label or key_name)
        title_text = JavaString(prompt_label or key_name)

        input_field = EditText(activity)
        input_field.setInputType(
          InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD
        )
        input_field.setTransformationMethod(PasswordTransformationMethod.getInstance())
        input_field.setSingleLine(True)
        input_field.setHint(cast("java.lang.CharSequence", hint_text))

        builder = AlertDialogBuilder(activity)
        builder.setTitle(cast("java.lang.CharSequence", title_text))
        if description:
          desc_text = JavaString(description)
          builder.setMessage(cast("java.lang.CharSequence", desc_text))
        builder.setView(input_field)

        refs["positive"] = _DialogClickListener(
          lambda _dialog, _which: finish(str(input_field.getText()))
        )
        refs["negative"] = _DialogClickListener(lambda _dialog, _which: finish(None))
        refs["cancel"] = _DialogCancelListener(lambda: finish(None))

        save_text = JavaString("Save")
        cancel_text = JavaString("Cancel")
        dialog = (
          builder.setPositiveButton(
            cast("java.lang.CharSequence", save_text), refs["positive"]
          )
          .setNegativeButton(
            cast("java.lang.CharSequence", cancel_text), refs["negative"]
          )
          .create()
        )
        dialog.setOnCancelListener(refs["cancel"])
        dialog.show()
        logger.info("Android API key prompt dialog shown successfully")
      except Exception:
        logger.exception("Failed to show Android key prompt")
        done.set()

    show_prompt()
    done.wait()
    return result["value"]


class AndroidNotificationManager(NotificationManager):
  """Android notification manager using PyJNIus NotificationCompat."""

  def __init__(self, app_name: str | None = None):
    self.ctx = _context()
    self.manager = self.ctx.getSystemService(Context.NOTIFICATION_SERVICE)
    _ensure_channel(self.ctx, self.manager)

  async def create_notification(
    self,
    title: str,
    body: str,
    on_clicked: Optional[Callable] = None,
    on_dismissed: Optional[Callable] = None,
    click_url: Optional[str] = None,
  ) -> None:
    logger.info("AndroidNotificationManager.create_notification started")
    notification_id = _rand_request_code()
    try:
      icon = self.ctx.getApplicationInfo().icon or AndroidRDrawable.ic_dialog_info
      logger.info("Using icon: %s", icon)
    except Exception as e:
      logger.warning("Failed to get app icon, using default: %s", e)
      icon = AndroidRDrawable.ic_dialog_info

    logger.info("Setting up click intent for main app package: org.claro.claro")
    click_intent = Intent()
    click_intent.setClassName("org.claro.claro", "org.kivy.android.PythonActivity")
    click_intent.setFlags(
      Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TOP
    )
    if click_url and click_url.startswith("claro://"):
      session_id = click_url.replace("claro://", "")
      click_intent.putExtra("session_id", JavaString(session_id))
      logger.info("Notification click will open session %s", session_id)

    logger.info("Creating PendingIntent with request code %s", notification_id)
    click_pi = PendingIntent.getActivity(
      self.ctx, notification_id, click_intent, _flags()
    )

    logger.info("Building notification with channel ID: %s", CHANNEL_ID)
    builder = (
      NotificationCompatBuilder(self.ctx, CHANNEL_ID)
      .setSmallIcon(icon)
      .setContentTitle(title)
      .setContentText(body)
      .setAutoCancel(True)
      .setPriority(NotificationCompat.PRIORITY_HIGH)
      .setDefaults(NotificationCompat.DEFAULT_ALL)
      .setContentIntent(click_pi)
    )

    try:
      logger.info("Calling notificationManager.notify(%s)", notification_id)
      self.manager.notify(notification_id, builder.build())
      logger.info("Notification %s notify call completed", notification_id)
    except Exception as e:
      logger.error("CRITICAL: Java notify call failed: %s", e)
      raise


class AndroidTimerManager(TimerManager):
  """Android timer manager using AlarmManager + p4a foreground services."""

  def __init__(self, app_name: str | None = None):
    self.ctx = _context()
    self.alarm_manager = self.ctx.getSystemService(Context.ALARM_SERVICE)

  def _schedule_alarm(self, intent: Any, request_code: int, trigger_ms: int) -> None:
    pi = PendingIntent.getForegroundService(self.ctx, request_code, intent, _flags())
    if BuildVersion.SDK_INT >= 23:
      self.alarm_manager.setExactAndAllowWhileIdle(
        AlarmManagerJava.RTC_WAKEUP, trigger_ms, pi
      )
    else:
      self.alarm_manager.setExact(AlarmManagerJava.RTC_WAKEUP, trigger_ms, pi)

  def schedule_timer(self, timer_config: TimerConfig, appconfig: Any = None) -> str:
    target = _pick_datetime(timer_config.timing)
    trigger_at = max(_millis(target), _millis(datetime.now()) + 1000)
    notification_name = timer_config.args[0] if timer_config.args else ""

    logger.info("=== SCHEDULING ALARM ===")
    logger.info(f"Target time: {target.isoformat()}")
    logger.info(f"Trigger timestamp (ms): {trigger_at}")
    logger.info(f"Current timestamp (ms): {_millis(datetime.now())}")
    logger.info(f"Notification name: {notification_name}")
    logger.info(f"Service class: {SERVICE_NOTIFIER}")

    intent = _service_intent(self.ctx, SERVICE_NOTIFIER, notification_name)
    logger.info(f"Intent created: {intent}")
    logger.info(f"Intent component: {intent.getComponent()}")
    logger.info(f"Intent argument: {intent.getStringExtra('pythonServiceArgument')}")

    request_code = _rand_request_code()
    logger.info(f"Request code: {request_code}")

    self._schedule_alarm(intent, request_code, trigger_at)
    timer_id = f"alarm-{request_code}"
    logger.info("Scheduled notifier service %s at %s", timer_id, target.isoformat())
    logger.info("=== ALARM SCHEDULED ===")
    return timer_id

  def schedule_daily(
    self, command: str, args: list[str], run_time: time, appconfig: Any = None
  ) -> None:
    now_ms = _millis(datetime.now())
    cal = Calendar.getInstance()
    cal.set(Calendar.HOUR_OF_DAY, run_time.hour)
    cal.set(Calendar.MINUTE, run_time.minute)
    cal.set(Calendar.SECOND, 0)
    cal.set(Calendar.MILLISECOND, 0)
    first_fire = cal.getTimeInMillis()
    if first_fire <= now_ms:
      cal.add(Calendar.DATE, 1)
      first_fire = cal.getTimeInMillis()

    intent = _service_intent(self.ctx, SERVICE_SCHEDULER)
    pi = PendingIntent.getForegroundService(self.ctx, 42_000, intent, _flags())
    self.alarm_manager.setRepeating(
      AlarmManagerJava.RTC_WAKEUP,
      first_fire,
      AlarmManagerJava.INTERVAL_DAY,
      pi,
    )
    logger.info("Scheduled daily scheduler service for %s", run_time.isoformat())

  def cancel_timer(self, timer_id: str) -> None:
    raise NotImplementedError(
      "Android timer cancellation not implemented; timers are fire-and-forget."
    )
