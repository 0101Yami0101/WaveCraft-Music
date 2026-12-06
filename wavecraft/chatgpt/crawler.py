"""
ChatGPT Selenium crawler for DALL-E 3 image generation.

- Persistent Chrome profile: login once, stays logged in for months
- undetected-chromedriver: bypasses Cloudflare / bot detection
- Human-like typing and random delays throughout
- Robust selector fallbacks for ChatGPT's frequently-changing DOM
- Blob + URL image download via session cookies

First run: browser opens visibly — log in manually. All subsequent runs
are fully automatic using the saved Chrome profile.
"""

import base64
import logging
import os
import random
import time
from pathlib import Path
from typing import Optional, Tuple

import undetected_chromedriver as uc
from selenium.common.exceptions import (
    ElementClickInterceptedException,
    ElementNotInteractableException,
    NoSuchElementException,
    StaleElementReferenceException,
    TimeoutException,
)
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

log = logging.getLogger(__name__)

# ── paths ──────────────────────────────────────────────────────────────────
_BASE_DIR    = Path(__file__).resolve().parent.parent
PROFILE_DIR  = _BASE_DIR / "assets" / "chrome_profile"
DATASET_DIR  = _BASE_DIR / "sd_env" / "lora" / "dataset"

# ── tunables ───────────────────────────────────────────────────────────────
CHATGPT_URL     = "https://chatgpt.com"
LOGIN_TIMEOUT   = 300   # seconds to wait for manual login
IMAGE_TIMEOUT   = 240   # seconds to wait for DALL-E image
MAX_RETRIES     = 3


def _installed_chrome_major() -> Optional[int]:
    """
    Major version of the Chrome actually installed, or None if it cannot be
    determined (in which case undetected-chromedriver falls back to its own
    guess). Chrome writes its version to the registry on every update, which
    is both cheaper and more reliable than launching the browser to ask it.
    """
    import re as _re
    import subprocess

    if os.name == "nt":
        for hive, key in (("HKCU", r"Software\Google\Chrome\BLBeacon"),
                          ("HKLM", r"SOFTWARE\Wow6432Node\Google\Update\Clients"
                                   r"\{8A69D345-D564-463c-AFF1-A69D9E530F96}")):
            try:
                out = subprocess.run(
                    ["reg", "query", f"{hive}\\{key}", "/v", "version"],
                    capture_output=True, text=True, timeout=10,
                ).stdout
            except (OSError, subprocess.SubprocessError):
                continue
            m = _re.search(r"version\s+REG_SZ\s+(\d+)\.", out)
            if m:
                return int(m.group(1))
        return None

    for exe in ("google-chrome", "chromium", "chromium-browser"):
        try:
            out = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=10).stdout
        except (OSError, subprocess.SubprocessError):
            continue
        m = _re.search(r"(\d+)\.", out)
        if m:
            return int(m.group(1))
    return None


def _discard_mismatched_driver(chrome_major: int) -> None:
    """
    Delete undetected-chromedriver's cached binary when it is built for a
    different Chrome. It caches under one fixed filename regardless of
    version, so a driver downloaded for last week's Chrome is reused
    silently and fails at session creation instead of at download.
    """
    import re as _re
    import subprocess

    cached = Path(os.getenv("APPDATA") or Path.home() / ".local/share") / "undetected_chromedriver"
    exe = cached / ("undetected_chromedriver.exe" if os.name == "nt" else "undetected_chromedriver")
    if not exe.is_file():
        return
    try:
        out = subprocess.run([str(exe), "--version"], capture_output=True, text=True, timeout=15).stdout
        found = _re.search(r"ChromeDriver\s+(\d+)\.", out)
        if found and int(found.group(1)) == chrome_major:
            return
        log.info(f"Cached driver is v{found.group(1) if found else '?'}, Chrome is "
                 f"v{chrome_major} — removing it so a matching one is fetched")
        exe.unlink()
    except (OSError, subprocess.SubprocessError) as exc:
        log.warning(f"Could not check the cached driver ({exc}); leaving it in place")


# ══════════════════════════════════════════════════════════════════════════
class ChatGPTCrawler:
    """Thin automation layer over ChatGPT for DALL-E 3 image generation."""

    def __init__(self):
        self.driver: Optional[uc.Chrome] = None
        self._wait: Optional[WebDriverWait] = None
        PROFILE_DIR.mkdir(parents=True, exist_ok=True)

    # ── lifecycle ──────────────────────────────────────────────────────────

    def start(self):
        log.info("Starting Chrome (undetected)...")
        opts = uc.ChromeOptions()
        opts.add_argument(f"--user-data-dir={PROFILE_DIR}")
        opts.add_argument("--no-first-run")
        opts.add_argument("--no-default-browser-check")
        opts.add_argument("--window-size=1440,900")
        opts.add_argument("--disable-notifications")

        # The installed Chrome's major version, passed explicitly. Leaving
        # version_main unset does NOT mean "match the browser" — it means
        # "fetch the newest driver", which breaks whenever a ChromeDriver
        # release lands before Chrome updates itself to the same major (as
        # it did with driver 154 against Chrome 153). Set
        # CHROME_MAJOR_VERSION only to override this.
        pinned = os.getenv("CHROME_MAJOR_VERSION", "").strip()
        version_main = int(pinned) if pinned.isdigit() else _installed_chrome_major()
        if version_main:
            log.info(f"Chrome {version_main} detected — matching the driver to it")
            _discard_mismatched_driver(version_main)

        self.driver = uc.Chrome(options=opts, headless=False, version_main=version_main)
        self.driver.set_script_timeout(120)   # for execute_async_script downloads
        self._wait  = WebDriverWait(self.driver, 30)
        log.info("Browser ready")

    def quit(self):
        if self.driver:
            try:
                self.driver.quit()
            except Exception:
                pass
            self.driver = None

    # ── login ──────────────────────────────────────────────────────────────

    def ensure_logged_in(self) -> bool:
        """
        Navigate to ChatGPT and confirm the session is authenticated.
        If not logged in, waits up to LOGIN_TIMEOUT seconds for the user
        to log in manually. After that first login the Chrome profile saves
        the session permanently — no manual step on future runs.
        """
        self.driver.get(CHATGPT_URL)

        # Wait for the page to render enough to judge login state — the
        # composer appears for both guests and logged-in users.
        try:
            WebDriverWait(self.driver, 30).until(
                lambda d: self._composer_present()
            )
        except TimeoutException:
            pass
        _jitter(1.5, 2.5)

        if self._is_logged_in():
            log.info("Session active — no login needed")
            return True

        log.info("=" * 60)
        log.info("NOT LOGGED IN — please log in manually in the browser.")
        log.info("This is a ONE-TIME step. The session will be saved.")
        log.info(f"Waiting up to {LOGIN_TIMEOUT // 60} minutes...")
        log.info("=" * 60)

        try:
            WebDriverWait(self.driver, LOGIN_TIMEOUT).until(
                lambda d: self._is_logged_in()
            )
            log.info("Login confirmed — session saved to Chrome profile")
            _jitter(2, 3)
            return True
        except TimeoutException:
            log.error("Login timed out after waiting")
            return False

    def _is_logged_in(self) -> bool:
        """
        Returns True when the session is authenticated.

        ChatGPT shows the composer + sidebar to logged-out guests too, so the
        reliable signal is the 'Log in' / 'Sign up' button: visible => guest,
        absent => authenticated. The caller waits for the page to render
        first, so by the time this runs the guest buttons (if any) are present.
        """
        # A visible 'Log in' / 'Sign up' button => definitely NOT logged in.
        guest_indicators = [
            (By.CSS_SELECTOR, "a[href*='/auth/login']"),
            (By.CSS_SELECTOR, "[data-testid='login-button']"),
            (By.XPATH, "//button[contains(., 'Log in')]"),
            (By.XPATH, "//a[contains(., 'Log in')]"),
            (By.XPATH, "//button[contains(., 'Sign up')]"),
            (By.XPATH, "//a[contains(., 'Sign up')]"),
        ]
        for by, sel in guest_indicators:
            try:
                el = self.driver.find_element(by, sel)
                if el.is_displayed():
                    return False
            except (NoSuchElementException, StaleElementReferenceException, Exception):
                pass

        # No guest buttons + the composer has rendered => authenticated.
        return self._composer_present()

    # ── core generation ────────────────────────────────────────────────────

    def generate_image(
        self,
        scene: str,
        output_path: str,
        reference_image: Optional[Path] = None,
    ) -> Optional[str]:
        """
        Ask ChatGPT to generate a DALL-E 3 image matching `scene`.
        Optionally attach `reference_image` as a style guide.
        Returns output_path on success, None on failure.
        """
        if not self.ensure_logged_in():
            return None

        prompt = _build_prompt(scene)

        for attempt in range(1, MAX_RETRIES + 1):
            log.info(f"Generation attempt {attempt}/{MAX_RETRIES}")
            try:
                self._open_new_chat()

                if reference_image and reference_image.exists():
                    self._attach_file(reference_image)
                    _jitter(1.5, 2.5)

                self._type_into_composer(prompt)
                self._send()

                if self._wait_and_save_generated_image(output_path):
                    self._delete_current_conversation()
                    return output_path

                # No image, or download failed — clean up before retrying
                log.warning("Attempt produced no usable image — retrying...")
                self._delete_current_conversation()

            except Exception as exc:
                log.warning(f"Attempt {attempt} failed: {exc}")
                try:
                    self._delete_current_conversation()
                except Exception:
                    pass
                _jitter(3, 6)

        log.error("All attempts exhausted")
        return None

    def generate_image_pair(
        self,
        scene: str,
        song_title: str,
        bg_output_path: str,
        thumbnail_output_path: str,
        reference_image: Optional[Path] = None,
        bg_prompt: Optional[str] = None,
        thumbnail_prompt: Optional[str] = None,
    ) -> Optional[Tuple[str, str]]:
        """
        Generate two images in one chat flow:
        1) base image from `scene`
        2) thumbnail variant with song title text behind the character

        `bg_prompt`/`thumbnail_prompt` replace the built prompts outright —
        that is how `local_art.py --edit` hands over a hand-tweaked version.
        Returns (bg_output_path, thumbnail_output_path) on success.
        """
        if not self.ensure_logged_in():
            return None

        first_prompt = bg_prompt or _build_prompt(scene)
        second_prompt = thumbnail_prompt or _build_thumbnail_prompt(song_title)

        for attempt in range(1, MAX_RETRIES + 1):
            log.info(f"Two-image generation attempt {attempt}/{MAX_RETRIES}")
            try:
                self._open_new_chat()

                if reference_image and reference_image.exists():
                    self._attach_file(reference_image)
                    _jitter(1.5, 2.5)

                # Image 1: normal scene render
                first_baseline_turns = self._assistant_turn_count()
                self._type_into_composer(first_prompt)
                self._send()
                first_img_url = self._wait_and_save_generated_image(
                    bg_output_path,
                    min_assistant_turns=first_baseline_turns,
                )
                if not first_img_url:
                    log.warning("Failed to save first image — retrying full attempt...")
                    self._delete_current_conversation()
                    continue

                # Image 2: thumbnail with title behind character
                second_baseline_turns = self._assistant_turn_count()
                self._type_into_composer(second_prompt)
                self._send()
                second_img_url = self._wait_and_save_generated_image(
                    thumbnail_output_path,
                    previous_image_url=first_img_url,
                    min_assistant_turns=second_baseline_turns,
                )
                if not second_img_url:
                    log.warning("Failed to save second image — retrying full attempt...")
                    self._delete_current_conversation()
                    continue

                self._delete_current_conversation()
                return (bg_output_path, thumbnail_output_path)

            except Exception as exc:
                log.warning(f"Attempt {attempt} failed: {exc}")
                try:
                    self._delete_current_conversation()
                except Exception:
                    pass
                _jitter(3, 6)

        log.error("All two-image attempts exhausted")
        return None

    # ── chat helpers ───────────────────────────────────────────────────────

    def _open_new_chat(self):
        self.driver.get(CHATGPT_URL)
        _jitter(2, 4)
        # Confirm still logged in — session could have expired mid-pipeline
        if not self._is_logged_in():
            log.warning("Session expired mid-run — waiting for re-login...")
            WebDriverWait(self.driver, LOGIN_TIMEOUT).until(
                lambda d: self._is_logged_in()
            )
        # Wait for the composer to be ready
        WebDriverWait(self.driver, 20).until(
            lambda d: self._composer_present()
        )
        _jitter(0.5, 1.0)

    def _composer_present(self) -> bool:
        for by, sel in [
            (By.ID,           "prompt-textarea"),
            (By.CSS_SELECTOR, "div[contenteditable='true']"),
        ]:
            try:
                if self.driver.find_element(by, sel):
                    return True
            except (NoSuchElementException, Exception):
                pass
        return False

    def _get_composer(self):
        """Return the message input element (must be logged in)."""
        for by, sel in [
            (By.ID,           "prompt-textarea"),
            (By.CSS_SELECTOR, "div[contenteditable='true'][data-lexical-editor]"),
            (By.CSS_SELECTOR, "div[contenteditable='true']"),
        ]:
            try:
                el = self.driver.find_element(by, sel)
                if el.is_displayed():
                    return el
            except (NoSuchElementException, Exception):
                pass
        raise RuntimeError("Composer not found — is the session still active?")

    def _type_into_composer(self, text: str):
        el = self._get_composer()
        _focus_box(self.driver, el)
        _jitter(0.3, 0.6)
        # A bare Enter SENDS the message in ChatGPT's box, so a prompt with line
        # breaks typed as-is goes out in pieces, one per line. Shift+Enter is
        # the composer's "new line", so that is what a line break is typed as.
        for ch in text.replace("\r\n", "\n").replace("\r", "\n"):
            if ch == "\n":
                el.send_keys(Keys.SHIFT, Keys.ENTER)
            else:
                el.send_keys(ch)
            time.sleep(random.uniform(0.02, 0.06))
        _jitter(0.4, 0.8)

    def _send(self):
        sent = False
        for by, sel in [
            (By.CSS_SELECTOR, "[data-testid='send-button']"),
            (By.CSS_SELECTOR, "button[aria-label='Send message']"),
            (By.CSS_SELECTOR, "button[aria-label='Send prompt']"),
        ]:
            try:
                btn = self.driver.find_element(by, sel)
                btn.click()
                sent = True
                break
            except (NoSuchElementException, Exception):
                pass

        if not sent:
            self._get_composer().send_keys(Keys.ENTER)

        _jitter(1.0, 2.0)

    def _attach_file(self, path: Path):
        """Click the attach button then send the file path to the hidden input."""
        for by, sel in [
            (By.CSS_SELECTOR, "button[aria-label='Attach files']"),
            (By.CSS_SELECTOR, "button[aria-label='Add photos or files']"),
            (By.CSS_SELECTOR, "[data-testid='attach-file-button']"),
        ]:
            try:
                self.driver.find_element(by, sel).click()
                _jitter(0.6, 1.2)
                break
            except (NoSuchElementException, Exception):
                pass

        try:
            file_input = WebDriverWait(self.driver, 5).until(
                EC.presence_of_element_located((By.CSS_SELECTOR, "input[type='file']"))
            )
            file_input.send_keys(str(path.resolve()))
            log.info(f"Attached reference image: {path.name}")
            _jitter(1.5, 2.5)
        except TimeoutException:
            log.warning("File input not found — skipping attachment")

    # ── wait for image ─────────────────────────────────────────────────────

    def _wait_for_generated_image(
        self,
        previous_image_url: Optional[str] = None,
        min_assistant_turns: Optional[int] = None,
    ) -> Optional[str]:
        """
        Wait for the generated image URL from the last assistant turn.

        Key behaviour: we download as soon as a NEW image appears and is not
        being re-generated — we do NOT wait for ChatGPT to finish streaming
        the text caption that follows the image.
        
        For multi-image generation: properly detects the second+ images by
        comparing URLs and turn counts.
        """
        log.info(f"Waiting for image generation (up to {IMAGE_TIMEOUT}s)...")
        deadline = time.time() + IMAGE_TIMEOUT
        text_only_checks = 0
        last_image_url = None
        confirmation_attempts = 0
        baseline_turn_count = min_assistant_turns if min_assistant_turns is not None else -1

        while time.time() < deadline:
            turn_count = self._assistant_turn_count()
            creating_image = self._is_creating_image()
            generating = self._is_generating()
            
            # Check if we've moved to a new turn (new assistant response)
            new_turn_started = (
                min_assistant_turns is not None
                and turn_count > baseline_turn_count
            )
            
            # If we have a new turn, stop waiting for it
            waiting_for_new_turn = (
                min_assistant_turns is not None
                and turn_count <= baseline_turn_count
                and not new_turn_started
            )

            current_url = self._get_assistant_image_url()

            # ── Check if we have a NEW image URL ──────────────────────────────
            if current_url and not creating_image:
                # Is this a new image (different from previous)?
                is_new_image = (
                    previous_image_url is None 
                    or current_url != previous_image_url
                )
                
                # Only require turn change if we're specifically tracking turns
                meets_turn_requirement = (
                    min_assistant_turns is None
                    or new_turn_started
                )
                
                if is_new_image and meets_turn_requirement:
                    # Image detected and it's different from the previous one
                    # If we haven't confirmed it yet, wait a moment to ensure it's stable
                    if current_url != last_image_url:
                        if confirmation_attempts == 0:
                            log.info(f"Image detected (turn {turn_count}) — confirming (1.5s)...")
                            last_image_url = current_url
                            confirmation_attempts += 1
                            time.sleep(1.5)
                            continue
                        else:
                            # Already confirmed once, check one more time
                            confirmation_attempts += 1
                            if confirmation_attempts >= 2:
                                log.info("Image confirmed stable — downloading now")
                                return current_url
                            time.sleep(0.5)
                            continue

            # Reset confirmation if the URL changed
            if current_url != last_image_url:
                confirmation_attempts = 0
                last_image_url = None

            # ── Handle states while waiting ──────────────────────────────────
            if creating_image or generating or waiting_for_new_turn:
                if creating_image or generating:
                    text_only_checks = 0
                remaining = int(deadline - time.time())
                state = (
                    "creating image"
                    if creating_image
                    else "streaming"
                    if generating
                    else "waiting for new turn"
                )
                log.debug(f"  ...{state} ({remaining}s left, turn {turn_count})")
                time.sleep(1.5)
                continue

            # ── No image and not generating — check for text-only refusal ────
            if self._assistant_has_text():
                text_only_checks += 1
                log.debug(f"  ...text but no image yet ({text_only_checks}/5)")
                if text_only_checks >= 5:
                    log.warning("Assistant replied with text only — no image generated")
                    return None
            
            time.sleep(2)

        # ── Timeout salvage ──────────────────────────────────────────────────
        url = self._get_assistant_image_url()
        if url:
            is_new = previous_image_url is None or url != previous_image_url
            if is_new:
                log.info("Timeout reached but NEW image is present — using it")
                return url
            else:
                log.error("Timed out — only the previous image is present (no new image)")
                return None

        log.error("Timed out with no image generated")
        return None

    def _is_generating(self) -> bool:
        """True while ChatGPT is still streaming / rendering a response."""
        for sel in [
            "[data-testid='stop-button']",
            "button[aria-label='Stop streaming']",
            "button[aria-label='Stop generating']",
        ]:
            try:
                el = self.driver.find_element(By.CSS_SELECTOR, sel)
                if el.is_displayed():
                    return True
            except (NoSuchElementException, StaleElementReferenceException, Exception):
                pass
        return False
#  Theme: Love Rollercoaster. Primary Color: Pink. Short-haired girl. Harley quinn inspired girl look and dress. Close-up camera angle.
    def _is_creating_image(self) -> bool:
        """
        True while the 'Creating image' generation placeholder is showing.
        Uses DOM element detection instead of text search to avoid false positives
        from streaming captions.
        """
        script = """
            // Look for image generation placeholder elements
            var placeholders = [
                document.querySelector('[data-testid*="image"]'),
                document.querySelector('[class*="creating"]'),
                document.querySelector('[class*="generating"]'),
                document.querySelector('.spinner'),
                document.querySelector('[role="progressbar"]'),
            ].filter(Boolean);
            
            // Check if assistant is still streaming (stop button visible)
            var stopBtn = document.querySelector('[data-testid="stop-button"]');
            if (stopBtn && stopBtn.offsetParent !== null) {
                // Streaming is active, check if an image exists yet
                var assistantMsg = document.querySelector('[data-message-author-role="assistant"]:last-of-type');
                if (assistantMsg) {
                    var img = assistantMsg.querySelector('img[src*="http"], img[src*="blob"], img[src*="data"]');
                    // If we have an image, streaming doesn't matter - image is ready
                    if (img && img.naturalWidth > 256 && img.naturalHeight > 256) {
                        return false;
                    }
                    // Still streaming and no image yet - mark as creating
                    var text = assistantMsg.innerText.toLowerCase();
                    if (text.includes('creating') || text.includes('generating')) {
                        return true;
                    }
                }
            }
            
            // Check for explicit placeholder elements
            return placeholders.length > 0;
        """
        try:
            return bool(self.driver.execute_script(script))
        except Exception as exc:
            log.debug(f"_is_creating_image check failed: {exc}")
            return False

    def _get_assistant_image_url(self) -> Optional[str]:
        """
        Return the NEWEST fully-loaded image inside the LAST assistant message.

        For multi-image generation in the same chat, returns the last image in DOM order
        (the most recently generated), not the largest one. This ensures we don't keep
        picking the same image twice in a two-image generation flow.

        Images inside the user's own message (the attached reference) are
        explicitly excluded, so the reference can never be mistaken for the
        generated artwork.
        
        Only returns images that are FULLY LOADED (naturalWidth > 0).
        """
        script = """
            var assistantTurns = document.querySelectorAll(
                '[data-message-author-role="assistant"]');
            var scope;
            if (assistantTurns.length > 0) {
                scope = assistantTurns[assistantTurns.length - 1];
            } else {
                scope = document.body;
            }
            var imgs = Array.from(scope.querySelectorAll('img'));
            // never consider an image that lives inside a user message
            imgs = imgs.filter(function(img) {
                return !img.closest('[data-message-author-role="user"]');
            });
            
            // Collect valid images
            var validImgs = [];
            for (var i = 0; i < imgs.length; i++) {
                var img = imgs[i];
                var w = img.naturalWidth, h = img.naturalHeight;
                var src = img.currentSrc || img.src || '';
                
                // Skip if not fully loaded
                if (w < 256 || h < 256) continue;
                
                // Skip if URL is not valid
                if (!(src.indexOf('http') === 0 || src.indexOf('blob:') === 0
                      || src.indexOf('data:') === 0)) continue;
                
                // Skip placeholder/loading images
                if (src.indexOf('loading') > -1 || src.indexOf('placeholder') > -1) continue;
                
                // Skip very small images (likely icons)
                if (w < 300 && h < 300) continue;
                
                validImgs.push({url: src, width: w, height: h, element: img});
            }
            
            if (validImgs.length === 0) return null;
            
            // Return the LAST valid image (most recently generated in multi-image flows)
            // This ensures we get the newest image, not the largest one from previous generations
            return validImgs[validImgs.length - 1].url;
        """
        try:
            return self.driver.execute_script(script)
        except Exception as exc:
            log.debug(f"Failed to get assistant image URL: {exc}")
            return None

    def _assistant_has_text(self) -> bool:
        """True if the last assistant message contains a real text response."""
        script = """
            var turns = document.querySelectorAll(
                '[data-message-author-role="assistant"]');
            if (turns.length === 0) return false;
            var last = turns[turns.length - 1];
            var txt = (last.innerText || '').trim();
            return txt.length > 15;
        """
        try:
            return bool(self.driver.execute_script(script))
        except Exception:
            return False

    def _assistant_turn_count(self) -> int:
        """Count assistant turns currently visible in the chat."""
        script = """
            return document.querySelectorAll(
                '[data-message-author-role="assistant"]').length;
        """
        try:
            return int(self.driver.execute_script(script) or 0)
        except Exception:
            return 0

    # ── image download ─────────────────────────────────────────────────────

    def _save_image(self, url: str, output_path: str) -> bool:
        """
        Download the image by fetching it inside the browser context.
        Handles http(s), blob: and data: URLs and sends the session cookies
        automatically, so authenticated ChatGPT image URLs download fine.
        """
        os.makedirs(os.path.dirname(output_path), exist_ok=True)

        script = """
            var done = arguments[arguments.length - 1];
            var url = arguments[0];
            
            // Add timeout to the fetch operation
            var timeoutId = setTimeout(function() {
                done('ERROR:fetch timeout after 30s');
            }, 30000);
            
            fetch(url, {credentials: 'include', timeout: 25000})
                .then(function(r) {
                    clearTimeout(timeoutId);
                    if (!r.ok) throw new Error('HTTP ' + r.status);
                    return r.blob();
                })
                .then(function(b) {
                    if (b.size === 0) throw new Error('Blob is empty');
                    var fr = new FileReader();
                    fr.onloadend = function() { done(fr.result); };
                    fr.onerror = function() { done('ERROR:filereader ' + fr.error); };
                    fr.readAsDataURL(b);
                })
                .catch(function(e) { 
                    clearTimeout(timeoutId);
                    done('ERROR:' + e.message); 
                });
        """
        try:
            log.debug(f"Downloading image from: {url[:80]}...")
            result = self.driver.execute_async_script(script, url)
        except TimeoutException:
            log.error("Image download script timed out (>120s)")
            return False
        except Exception as exc:
            log.error(f"In-browser fetch failed: {exc}")
            return False

        if not result or not isinstance(result, str):
            log.error(f"Invalid response from fetch: {type(result)}")
            return False

        if result.startswith("ERROR"):
            log.error(f"Fetch error: {result}")
            return False

        try:
            # Validate the data URL format
            if not result.startswith("data:"):
                log.error(f"Invalid data URL format: {result[:50]}")
                return False
                
            _, b64 = result.split(",", 1)
            if not b64:
                log.error("Base64 data is empty")
                return False
                
            image_data = base64.b64decode(b64)
            if len(image_data) < 1024:  # Less than 1KB is likely an error
                log.error(f"Downloaded image too small ({len(image_data)} bytes)")
                return False
                
            with open(output_path, "wb") as f:
                f.write(image_data)
            size_kb = os.path.getsize(output_path) // 1024
            log.info(f"✓ Image downloaded successfully ({size_kb} KB)")
            return True
        except Exception as exc:
            log.error(f"Decoding/saving image failed: {exc}")
            # Clean up partial file
            try:
                if os.path.exists(output_path):
                    os.remove(output_path)
            except Exception:
                pass
            return False

    def _wait_and_save_generated_image(
        self,
        output_path: str,
        previous_image_url: Optional[str] = None,
        min_assistant_turns: Optional[int] = None,
    ) -> Optional[str]:
        """
        Wait for a generated image and save it to output_path.
        Returns the saved image URL on success, None on failure.
        """
        img_url = self._wait_for_generated_image(
            previous_image_url=previous_image_url,
            min_assistant_turns=min_assistant_turns,
        )
        if not img_url:
            log.warning("No image URL obtained from wait_for_generated_image")
            return None

        # Retry saving with exponential backoff
        for save_try in range(1, 4):
            log.info(f"Attempting to save image (try {save_try}/3)...")
            if self._save_image(img_url, output_path):
                log.info(f"✓ Successfully saved to: {output_path}")
                return img_url
                
            if save_try < 3:
                wait_time = 2 ** save_try  # 4s, 8s
                log.warning(f"Download attempt {save_try} failed — retrying in {wait_time}s...")
                time.sleep(wait_time)
                # Try to refresh the image URL in case it changed
                fresh_url = self._get_assistant_image_url()
                if fresh_url and fresh_url != img_url:
                    log.info("Image URL changed — using new URL")
                    img_url = fresh_url
        
        log.error("All download attempts failed")
        return None

    # ── conversation cleanup ───────────────────────────────────────────────

    def _delete_current_conversation(self):
        """
        Delete the active conversation so chat history doesn't pile up —
        every run starts a fresh chat. Best-effort: never raises, since a
        failed cleanup must not fail the pipeline run.
        """
        try:
            convo = self._find_active_conversation()
            if convo is None:
                log.warning("Cleanup: active conversation not found")
                return

            # Hover over the row to reveal the trailing options ("...") button
            ActionChains(self.driver).move_to_element(convo).perform()
            _jitter(0.5, 1.0)

            opts = self._find_options_button(convo)
            if opts is None:
                log.warning("Cleanup: conversation options button not found")
                return
            opts.click()
            _jitter(0.5, 1.0)

            # Click "Delete" in the popup menu
            if not self._click_first([
                (By.XPATH, "//*[@role='menuitem'][contains(., 'Delete')]"),
                (By.XPATH, "//*[@role='menuitem'][contains(., 'delete')]"),
            ]):
                log.warning("Cleanup: 'Delete' menu item not found")
                return
            _jitter(0.6, 1.0)

            # Confirm in the dialog
            if self._click_first([
                (By.CSS_SELECTOR,
                 "button[data-testid='delete-conversation-confirm-button']"),
                (By.XPATH, "//div[@role='dialog']//button[contains(., 'Delete')]"),
            ]):
                log.info("Conversation deleted")
                _jitter(1.0, 1.5)
            else:
                log.warning("Cleanup: delete confirm button not found")

        except Exception as exc:
            log.warning(f"Cleanup: could not delete conversation: {exc}")

    def _find_active_conversation(self):
        """Return the sidebar link of the currently-open conversation."""
        for by, sel in [
            (By.CSS_SELECTOR, "nav a[href^='/c/'][data-active]"),
            (By.CSS_SELECTOR, "nav a[aria-current='page']"),
            (By.CSS_SELECTOR, "nav a[href^='/c/']"),          # fallback: first chat
        ]:
            try:
                el = self.driver.find_element(by, sel)
                if el.is_displayed():
                    return el
            except (NoSuchElementException, StaleElementReferenceException, Exception):
                pass
        return None

    def _find_options_button(self, convo):
        """Return the '...' options button for a conversation row."""
        try:
            btn = convo.find_element(By.XPATH, ".//button")
            if btn.is_displayed():
                return btn
        except (NoSuchElementException, StaleElementReferenceException, Exception):
            pass
        for by, sel in [
            (By.CSS_SELECTOR, "button[aria-label='Open conversation options']"),
            (By.CSS_SELECTOR, "button[aria-label*='options']"),
        ]:
            try:
                el = self.driver.find_element(by, sel)
                if el.is_displayed():
                    return el
            except (NoSuchElementException, StaleElementReferenceException, Exception):
                pass
        return None

    def _click_first(self, locators) -> bool:
        """Click the first visible element matching any locator. True if clicked."""
        for by, sel in locators:
            try:
                el = self.driver.find_element(by, sel)
                if el.is_displayed():
                    el.click()
                    return True
            except (NoSuchElementException, StaleElementReferenceException, Exception):
                pass
        return False


# ══════════════════════════════════════════════════════════════════════════
# helpers
# ══════════════════════════════════════════════════════════════════════════

def _jitter(lo: float, hi: float):
    time.sleep(random.uniform(lo, hi))


def _focus_box(driver, el) -> None:
    """
    Put the cursor in ChatGPT's message box.

    A real click lands on the middle of the box, and in some layouts ChatGPT's
    own button row sits over that spot, so the click is refused ("element
    click intercepted") and every attempt failed before a word was typed
    (seen 2026-11-28 on Chrome 158). Focusing the box directly does the same
    job: typing goes to whatever has focus.
    """
    try:
        el.click()
    except (ElementClickInterceptedException, ElementNotInteractableException):
        log.info("Message box is covered by another element; focusing it directly.")
        driver.execute_script(
            "arguments[0].scrollIntoView({block: 'center'}); arguments[0].focus();", el
        )
#  Theme: Warrior's Battlecry. Unique brighter but rough color scheme. War inspired mini-skirt and tops to look like war outfit

def _build_prompt(scene: str) -> str:
    return (
        "Generate a high-quality anime illustration in WIDE 16:9 LANDSCAPE format "
        "(like a cinema screen or YouTube video — much wider than tall). "
        "The entire canvas must be filled edge-to-edge in landscape orientation; "
        "do NOT produce a portrait or square image. do not add name of the theme/scene directly in the image."
        "Art style: dark fantasy anime, 2D cel-shaded, moody atmospheric colors, "
        "ultra-detailed, professional anime key visual. "
        "The attached reference image defines the ART STYLE AND AESTHETIC ONLY — "
        "dark tones, gothic mood, detailed linework, dramatic lighting. "
        "IMPORTANT: Create a COMPLETELY ORIGINAL composition. "
        "The character design, outfit, pose, camera angle, and background scene "
        "must ALL be different from the reference — do not copy or closely imitate "
        "the reference composition in any way. "
        "Think of an entirely new setup: different body pose, different environment, "
        "unique character look — while keeping the same dark gothic hot anime aesthetic "
        "and quality level as the reference. "
        "Follow the scene's own face, hair, outfit, pose, camera angle, shot size, palette, "
        "lighting, expression and rendering exactly — those are chosen deliberately to make "
        "this song's artwork unlike the last one's, so do not drift back toward a default "
        "look, a default camera distance, or the reference's own character. "
        "In particular: do NOT reuse the reference character's face — draw the face the "
        "scene describes (its shape, eyes, skin tone and marks), so she is clearly a "
        "different woman. Do NOT default to a front-facing standing pose — use the scene's "
        "pose and camera angle even if they are unusual. If the scene's outfit is modern "
        "(shorts, jeans, hoodie, tracksuit...), draw it as real modern clothing with the "
        "described gothic touch, not as a fantasy gown or armour. The scene's rendering "
        "note shifts the finish within the dark gothic anime look; it does not leave it. "
        "If colors in the below defined scene are two generic, you can optimise it to make it more unique "
        f"Scene to illustrate: {scene}"
    )


def _build_thumbnail_prompt(song_title: str) -> str:
    """
    The title must read as a poster headline the character happens to stand
    in front of — not as text squeezed into whatever gap she leaves.

    Told only to put the title "behind the character", the model treats her
    silhouette as an obstacle: it shrinks the words, bends them around her,
    or parks them in a corner. So the instruction here is the opposite —
    lay the headline out first, full width, and let her cover whatever she
    covers. Partial letters are explicitly fine, because that overlap is
    what makes it look like two real layers.
    """
    return (
        "Create a second, separate image as a YouTube thumbnail in WIDE 16:9 LANDSCAPE "
        "format (much wider than tall — like a standard YouTube thumbnail). "
        "The entire canvas must be filled edge-to-edge in landscape orientation; "
        "do NOT produce a portrait or square image. "
        "Use the same character, outfit, colours and visual style as the previous image. "
        "\n\nBuild it as three separate layers:\n"
        "1. BACK: the atmospheric scene.\n"
        f"2. MIDDLE: the song title, exactly '{song_title}', as one big poster headline "
        "laid out across the frame as if the character were not there — large, bold, "
        "confident type, roughly centred, spanning most of the width, sitting high enough "
        "that it frames her rather than sits on her feet.\n"
        "3. FRONT: the character, drawn over the title.\n"
        "\nCRITICAL about the title: lay the type out FIRST, at full size, and only then "
        "place the character on top of it. She WILL overlap the lettering and that is "
        "exactly what is wanted — letters partly hidden behind her body, hair or weapon "
        "look right, the way a film poster does. Do NOT shrink the title, do NOT squeeze "
        "it into an empty gap, do NOT push it to one side or into a corner, do NOT curve "
        "or arch it around her silhouette, and do NOT break it onto odd lines to avoid "
        "her. A reader should still recognise the title from the parts that show. "
        "Give the type a colour and treatment that suits the artwork's palette. "
        "Do not include logos, watermarks, or any text other than the title."
    )


# Deliberately one fixed image, not a rotation: this is the reference that
# defines the channel's look, and it stays put so the style stays anchored.
# Variety is the prompt's job — services/variety.py rolls the hair, outfit,
# palette, setting, prop, framing and lighting per song, and the scene is
# written to those. Rotating the reference as well was tried and reverted:
# it moves the style itself, which is the one thing that should not move.
_FIXED_REFERENCE = DATASET_DIR / "file_00000000f5c071fab435a21341026fae.png"


def _pick_reference_image() -> Optional[Path]:
    """Return the fixed style reference image."""
    return _FIXED_REFERENCE if _FIXED_REFERENCE.exists() else None


# ══════════════════════════════════════════════════════════════════════════
# public API (drop-in for bg.py)
# ══════════════════════════════════════════════════════════════════════════

def generate_bg_image(scene: str, output_path: str) -> str:
    """Generate a background image via ChatGPT and return output_path."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s  %(message)s")

    reference = _pick_reference_image()
    if reference:
        log.info(f"Using style reference: {reference.name}")
    else:
        log.warning("No reference image found — generating without style guide")

    crawler = ChatGPTCrawler()
    try:
        crawler.start()
        result = crawler.generate_image(scene, output_path, reference_image=reference)
        if not result:
            raise RuntimeError("ChatGPT image generation failed after all retries")
        return result
    finally:
        crawler.quit()


def build_prompts(scene: str, song_title: str) -> Tuple[str, str]:
    """The two prompts as they would be sent — for previewing or editing."""
    return _build_prompt(scene), _build_thumbnail_prompt(song_title)


def generate_bg_and_thumbnail_images(
    scene: str,
    song_title: str,
    bg_output_path: str,
    thumbnail_output_path: str,
    bg_prompt: Optional[str] = None,
    thumbnail_prompt: Optional[str] = None,
) -> Tuple[str, str]:
    """
    Generate both the background image and a thumbnail variant via ChatGPT.
    Returns (bg_output_path, thumbnail_output_path).
    """
    logging.basicConfig(level=logging.INFO, format="%(levelname)s  %(message)s")

    reference = _pick_reference_image()
    if reference:
        log.info(f"Using style reference: {reference.name}")
    else:
        log.warning("No reference image found — generating without style guide")

    crawler = ChatGPTCrawler()
    try:
        crawler.start()
        result = crawler.generate_image_pair(
            scene=scene,
            song_title=song_title,
            bg_output_path=bg_output_path,
            thumbnail_output_path=thumbnail_output_path,
            reference_image=reference,
            bg_prompt=bg_prompt,
            thumbnail_prompt=thumbnail_prompt,
        )
        if not result:
            raise RuntimeError("ChatGPT two-image generation failed after all retries")
        return result
    finally:
        crawler.quit()
