import asyncio
import os
import re
import shutil
import tempfile
from urllib.parse import urljoin
from patchright.async_api import async_playwright
from hcaptcha_challenger import AgentV, AgentConfig

URL_AWAL = "https://www.vpnjantit.com/"
URL_SERVER_ID = "https://www.vpnjantit.com/free-ssh-indonesia"
TARGET_HOST = "indo9.vpnjantit.com"
USERNAME = "has7777"
PASSWORD = "has7777"
FALLBACK_MODEL = "gemini-3.5-flash-lite"
MAX_COBA_CAPTCHA = 4

MODEL_TERPILIH = None


def pilih_model_terbaik(api_key):
    """Cari model Gemini aktif terkuat (hanya dipanggil jika hCaptcha muncul)."""
    try:
        from google import genai
        client = genai.Client(api_key=api_key)
        daftar_raw = []
        for m in client.models.list():
            nama = getattr(m, "name", "")
            if nama.startswith("models/"):
                nama = nama[len("models/"):]
            if not nama.startswith("gemini-"):
                continue
            rendah = nama.lower()
            kata_tolak = (
                "embedding", "tts", "audio", "live", "image", "veo",
                "imagen", "robotics", "computer", "aqa", "nano-banana",
                "1.5", "2.0", "2.5-flash", "2.5-pro"
            )
            if any(k in rendah for k in kata_tolak):
                continue
            daftar_raw.append(nama)

        def skor_model(nama):
            rendah = nama.lower()
            cocok = re.search(r"gemini-(\d+(?:\.\d+)?)", rendah)
            versi = float(cocok.group(1)) if cocok else 0.0
            if versi >= 4.0:
                tier = 4
            elif "flash" in rendah and "lite" not in rendah:
                tier = 3
            elif "pro" in rendah:
                tier = 2
            elif "flash-lite" in rendah:
                tier = 1
            else:
                tier = 0
            stabil = 0 if ("preview" in rendah or "exp" in rendah) else 1
            return (tier, versi, stabil, nama)

        kandidat = sorted(set(daftar_raw), key=skor_model, reverse=True)
        if FALLBACK_MODEL not in kandidat:
            kandidat.append(FALLBACK_MODEL)

        for model_coba in kandidat:
            try:
                client.models.generate_content(model=model_coba, contents="OK")
                print(f"[Model] Terpilih & terverifikasi aktif: {model_coba}", flush=True)
                return model_coba
            except Exception as e:
                print(f"[Model] Lewati {model_coba}: {str(e)[:100]}", flush=True)
    except Exception as e:
        print(f"[Model] Gagal cek daftar model ({e}), pakai default {FALLBACK_MODEL}", flush=True)

    return FALLBACK_MODEL


def paksa_model_gemini(target_model):
    """Alihkan model Gemini lama di hcaptcha-challenger ke model aktif."""
    try:
        import google.genai.models as genai_models
    except Exception:
        return

    def ganti_jika_perlu(nilai):
        if isinstance(nilai, str) and "gemini-" in nilai and target_model not in nilai:
            return target_model
        return nilai

    def bungkus_sync(func):
        def wrapper(self, *args, **kwargs):
            if "model" in kwargs:
                kwargs["model"] = ganti_jika_perlu(kwargs["model"])
            elif args:
                args = (ganti_jika_perlu(args[0]), *args[1:])
            return func(self, *args, **kwargs)
        return wrapper

    def bungkus_async(func):
        async def wrapper(self, *args, **kwargs):
            if "model" in kwargs:
                kwargs["model"] = ganti_jika_perlu(kwargs["model"])
            elif args:
                args = (ganti_jika_perlu(args[0]), *args[1:])
            return await func(self, *args, **kwargs)
        return wrapper

    if hasattr(genai_models, "Models") and hasattr(genai_models.Models, "generate_content"):
        genai_models.Models.generate_content = bungkus_sync(genai_models.Models.generate_content)
    if hasattr(genai_models, "AsyncModels") and hasattr(genai_models.AsyncModels, "generate_content"):
        genai_models.AsyncModels.generate_content = bungkus_async(genai_models.AsyncModels.generate_content)


def siapkan_model_hcaptcha(api_key):
    global MODEL_TERPILIH
    if MODEL_TERPILIH is None:
        MODEL_TERPILIH = pilih_model_terbaik(api_key)
        paksa_model_gemini(MODEL_TERPILIH)
    return MODEL_TERPILIH


async def bersihkan_iklan(page):
    """Hapus pop-up offerwall ('View a short ad') & banner melayang tanpa memblokir jaringan iklan."""
    await page.evaluate(
        """() => {
            const selectorHapus = [
                '.fc-ab-root',
                '.fc-dialog-overlay',
                '.fc-monetization-dialog-container',
                '.fc-message-root',
                'ins.adsbygoogle[data-anchor-status]',
                'iframe[id^="aswift_"]'
            ];
            for (const sel of selectorHapus) {
                document.querySelectorAll(sel).forEach(el => {
                    if (sel.startsWith('iframe')) {
                        const rect = el.getBoundingClientRect();
                        const style = window.getComputedStyle(el);
                        if (style.position === 'fixed' || rect.height > 200) {
                            el.style.display = 'none';
                        }
                    } else {
                        el.remove();
                    }
                });
            }

            document.documentElement.style.overflow = 'auto';
            document.body.style.overflow = 'auto';
            document.body.style.position = 'static';

            document.querySelectorAll('div, section, aside').forEach(el => {
                const st = window.getComputedStyle(el);
                if (st.position === 'fixed' && parseInt(st.zIndex || '0', 10) >= 100) {
                    const teks = (el.innerText || '').toLowerCase();
                    if (
                        teks.includes('view a short ad') ||
                        teks.includes('i love you guys') ||
                        teks.includes('play points') ||
                        teks.includes('free vpn server') ||
                        teks.includes('ssh tunnel accounts') ||
                        teks.includes('premium vpn subscription')
                    ) {
                        el.remove();
                    }
                }
            });
        }"""
    )


async def klik_aman(page, locator, nama_langkah):
    """Klik tombol/link; jika kena iklan vignette, tutup atau buka tujuan dengan Referer asli."""
    await bersihkan_iklan(page)
    url_sebelum = page.url
    href = await locator.get_attribute("href")

    try:
        await locator.scroll_into_view_if_needed(timeout=5000)
        await locator.click(force=True, timeout=5000)
    except Exception as e:
        print(f"[{nama_langkah}] Klik gagal ({e}), coba lanjut via href...", flush=True)

    await page.wait_for_timeout(3000)

    if "#google_vignette" in page.url:
        print(f"[{nama_langkah}] Terkena #google_vignette, mencoba tekan Escape & klik ulang...", flush=True)
        try:
            await page.keyboard.press("Escape")
            await page.wait_for_timeout(1000)
            await bersihkan_iklan(page)
            if "#google_vignette" in page.url:
                await page.go_back(wait_until="domcontentloaded", timeout=15000)
                await page.wait_for_timeout(1500)
                await locator.click(force=True, timeout=5000)
                await page.wait_for_timeout(3000)
        except Exception:
            pass

    if (
        href
        and not href.startswith("#")
        and not href.lower().startswith("javascript")
        and (page.url == url_sebelum or "#google_vignette" in page.url)
    ):
        tujuan = urljoin(url_sebelum, href)
        print(f"[{nama_langkah}] Lanjut buka dengan Referer: {tujuan}", flush=True)
        await page.goto(tujuan, referer=url_sebelum, wait_until="load", timeout=45000)
        await page.wait_for_timeout(3000)

    await bersihkan_iklan(page)
    print(f"[{nama_langkah}] URL sekarang: {page.url}", flush=True)


async def isi_input_aman(locator, teks):
    """Klik, hapus readonly, lalu ketik seperti pengguna biasa."""
    await locator.scroll_into_view_if_needed()
    await locator.click(force=True)
    await locator.evaluate("el => el.removeAttribute('readonly')")
    await locator.fill("")
    await locator.press_sequentially(teks, delay=60)


async def buka_halaman_form(page):
    """Buka daftar server SSH Indonesia lalu klik Indonesia 9."""
    print(f"Membuka daftar server Indonesia: {URL_SERVER_ID}", flush=True)
    await page.goto(URL_SERVER_ID, wait_until="domcontentloaded", timeout=45000)
    await page.wait_for_timeout(3000)
    await bersihkan_iklan(page)

    tombol_langsung = page.locator(
        'a[href*="indo9" i]:has-text("Create"), a[href*="indonesia-9" i]:has-text("Create")'
    ).first

    if await tombol_langsung.count() == 0:
        print("Server Indonesia 9 belum terlihat, coba lewat halaman utama...", flush=True)
        await page.goto(URL_AWAL, wait_until="domcontentloaded", timeout=45000)
        await page.wait_for_timeout(3000)
        await bersihkan_iklan(page)
        await page.goto(URL_SERVER_ID, referer=URL_AWAL, wait_until="domcontentloaded", timeout=45000)
        await page.wait_for_timeout(3000)
        await bersihkan_iklan(page)

    if await tombol_langsung.count() > 0:
        tombol_pilih_server = tombol_langsung
    else:
        kartu_server = page.locator(
            f'div:has-text("{TARGET_HOST}"), article:has-text("{TARGET_HOST}"), section:has-text("{TARGET_HOST}")'
        ).filter(
            has=page.locator(
                'a:has-text("Create Username SSH Tunnel"), button:has-text("Create Username SSH Tunnel")'
            )
        ).last
        await kartu_server.wait_for(state="attached", timeout=25000)
        tombol_pilih_server = kartu_server.locator(
            'a:has-text("Create Username SSH Tunnel"), button:has-text("Create Username SSH Tunnel")'
        ).first

    await klik_aman(page, tombol_pilih_server, "Pilih Indonesia 9")
    return page.url


async def periksa_form(page):
    """Deteksi jenis CAPTCHA yang muncul di dalam formulir."""
    return await page.evaluate(
        """() => {
            let jenis = 'none';
            if (document.querySelector('.h-captcha, iframe[src*="hcaptcha.com"], textarea[name="h-captcha-response"]')) {
                jenis = 'hcaptcha';
            } else if (document.querySelector('.cf-turnstile, iframe[src*="challenges.cloudflare.com"], input[name="cf-turnstile-response"]')) {
                jenis = 'turnstile';
            } else if (document.querySelector('.g-recaptcha, textarea[name="g-recaptcha-response"]')) {
                jenis = 'recaptcha';
            }
            return { jenis_captcha: jenis };
        }"""
    )


async def cek_token_hcaptcha(page):
    try:
        token = await page.evaluate(
            """() => {
                const ta = document.querySelector('textarea[name="h-captcha-response"]');
                return ta ? ta.value : '';
            }"""
        )
        return bool(token and len(token) > 20)
    except Exception:
        return False


async def cek_token_turnstile(page):
    try:
        token = await page.evaluate(
            """() => {
                const inp = document.querySelector('input[name="cf-turnstile-response"]');
                return inp ? inp.value : '';
            }"""
        )
        return bool(token and len(token) > 20)
    except Exception:
        return False


async def klik_frame_turnstile(page):
    """Cari frame challenges.cloudflare.com secara langsung dan klik kotak centangnya."""
    frame_cf = None
    for f in page.frames:
        if "challenges.cloudflare.com" in (f.url or ""):
            frame_cf = f
            break

    if not frame_cf:
        print("[Turnstile] Frame challenges.cloudflare.com belum ditemukan di page.frames", flush=True)
        return False

    print(f"[Turnstile] Frame ditemukan: {frame_cf.url[:80]}...", flush=True)

    # Cara 1: Klik langsung checkbox di dalam frame
    for sel in ('input[type="checkbox"]', 'label.cb-lb', '.cb-lb', 'span.mark'):
        try:
            el = frame_cf.locator(sel).first
            if await el.count() > 0:
                box = await el.bounding_box()
                if box and box["width"] > 0:
                    tx = box["x"] + box["width"] / 2
                    ty = box["y"] + box["height"] / 2
                    print(f"[Turnstile] Klik elemen {sel} di ({tx:.1f}, {ty:.1f})", flush=True)
                    await page.mouse.move(tx - 35, ty + 15, steps=10)
                    await page.wait_for_timeout(150)
                    await page.mouse.move(tx, ty, steps=10)
                    await page.wait_for_timeout(120)
                    await page.mouse.click(tx, ty)
                    return True
        except Exception:
            pass

    # Cara 2: Klik berdasarkan koordinat elemen iframe-nya langsung
    try:
        fe = await frame_cf.frame_element()
        box = await fe.bounding_box()
        if box and box["width"] > 0:
            tx = box["x"] + 28
            ty = box["y"] + box["height"] / 2
            print(f"[Turnstile] Klik via frame_element di ({tx:.1f}, {ty:.1f}) | box={box}", flush=True)
            await page.mouse.move(tx - 35, ty + 15, steps=10)
            await page.wait_for_timeout(150)
            await page.mouse.move(tx, ty, steps=10)
            await page.wait_for_timeout(120)
            await page.mouse.click(tx, ty)
            return True
    except Exception as e:
        print(f"[Turnstile] Gagal ambil frame_element: {e}", flush=True)

    return False


async def selesaikan_turnstile(page, percobaan):
    """Tunggu auto-verifikasi Turnstile, lalu klik frame Cloudflare secara langsung."""
    print("Terdeteksi Cloudflare Turnstile, menggulir ke widget...", flush=True)
    wadah = page.locator(".cf-turnstile").first
    if await wadah.count() > 0:
        await wadah.scroll_into_view_if_needed()
    await page.wait_for_timeout(3000)

    sudah_ss_klik = False

    for i in range(16):
        if await cek_token_turnstile(page):
            print("Cloudflare Turnstile TERPECAHKAN!", flush=True)
            await page.screenshot(path=f"vj_3_turnstile_coba{percobaan}.png", full_page=True)
            return True

        if i in (2, 7, 11):
            berhasil_klik = await klik_frame_turnstile(page)
            if berhasil_klik and not sudah_ss_klik:
                await page.wait_for_timeout(2000)
                await page.screenshot(path=f"vj_3_turnstile_klik_coba{percobaan}.png", full_page=False)
                sudah_ss_klik = True
                continue

        await page.wait_for_timeout(1500)

    await page.screenshot(path=f"vj_3_turnstile_coba{percobaan}.png", full_page=True)
    return await cek_token_turnstile(page)


async def kirim_form_dan_cek(page):
    await bersihkan_iklan(page)
    tombol_submit = page.locator(
        '#tombol, button:has-text("Create Username SSH Tunnel"), input[value*="Create Username" i], button[type="submit"]'
    ).first
    await tombol_submit.scroll_into_view_if_needed()
    await tombol_submit.click(force=True)

    await page.wait_for_timeout(8000)
    await bersihkan_iklan(page)
    await page.screenshot(path="vj_4_hasil.png", full_page=True)

    teks_hasil = await page.inner_text("body")
    print("\n=== CUPLIKAN HASIL HALAMAN ===", flush=True)
    print(teks_hasil[:1800], flush=True)

    rendah = teks_hasil.lower()
    if (
        "congratulation" in rendah
        or "has been create" in rendah
        or f"{USERNAME}-vpnjantit" in rendah
        or "active until" in rendah
    ):
        return True
    return False


def buat_agent_config(api_key, target_model):
    agent_config = AgentConfig(GEMINI_API_KEY=api_key)
    for nama_field, nilai in list(vars(agent_config).items()):
        if isinstance(nilai, str) and "gemini-" in nilai.lower():
            object.__setattr__(agent_config, nama_field, target_model)
    return agent_config


async def buka_browser_persisten(p, user_data_dir):
    """Buka Google Chrome stabil (rekomendasi Patchright untuk Turnstile), fallback ke Chromium."""
    opsi_dasar = {
        "headless": False,
        "no_viewport": True,
        "locale": "en-US",
        "timezone_id": "Asia/Jakarta",
        "args": ["--window-size=1280,800"],
    }
    try:
        context = await p.chromium.launch_persistent_context(
            user_data_dir=user_data_dir,
            channel="chrome",
            **opsi_dasar,
        )
        print("[Browser] Menggunakan Google Chrome stabil (channel='chrome')", flush=True)
        return context
    except Exception as e:
        print(f"[Browser] channel='chrome' tidak tersedia ({str(e)[:100]}), fallback ke Chromium...", flush=True)
        return await p.chromium.launch_persistent_context(
            user_data_dir=user_data_dir,
            **opsi_dasar,
        )


async def jalankan_satu_percobaan(p, percobaan, api_key):
    print(f"\n=== PERCOBAAN KE-{percobaan} (SESI BROWSER PERSISTEN BARU) ===", flush=True)
    user_data_dir = tempfile.mkdtemp(prefix=f"vj_profile_{percobaan}_")
    context = None

    try:
        context = await buka_browser_persisten(p, user_data_dir)
        page = context.pages[0] if context.pages else await context.new_page()

        await buka_halaman_form(page)
        await bersihkan_iklan(page)

        input_user = page.locator('#cv-user, input[placeholder="myvpn123"], input[name*="user" i]').first
        await input_user.wait_for(state="visible", timeout=25000)
        input_pass = page.locator('#cv-pass, input[placeholder="Password"], input[name*="pass" i]').first

        await isi_input_aman(input_user, USERNAME)
        await page.wait_for_timeout(400)
        await isi_input_aman(input_pass, PASSWORD)
        await page.wait_for_timeout(600)

        tombol_submit = page.locator(
            '#tombol, button:has-text("Create Username SSH Tunnel")'
        ).first
        if await tombol_submit.count() > 0:
            await tombol_submit.scroll_into_view_if_needed()
        await page.wait_for_timeout(3000)

        info_form = await periksa_form(page)
        jenis = info_form["jenis_captcha"]
        print(f"[Form] Jenis CAPTCHA terdeteksi: {jenis}", flush=True)
        await page.screenshot(path=f"vj_2_form_coba{percobaan}.png", full_page=True)

        if jenis == "turnstile":
            if await selesaikan_turnstile(page, percobaan):
                print("Mengirim formulir setelah Turnstile lolos...", flush=True)
                return await kirim_form_dan_cek(page)
            print("Cloudflare Turnstile belum berhasil diverifikasi.", flush=True)
            return False

        elif jenis == "hcaptcha":
            if not api_key:
                print("ERROR: hCaptcha muncul tetapi GEMINI_API_KEY kosong.", flush=True)
                return False

            target_model = siapkan_model_hcaptcha(api_key)
            iframe_cb = page.locator('iframe[src*="hcaptcha.com"][src*="frame=checkbox"]').first
            await iframe_cb.wait_for(state="visible", timeout=15000)
            await iframe_cb.scroll_into_view_if_needed()
            await page.wait_for_timeout(800)

            print(f"Memecahkan hCaptcha dengan Gemini AI Solver ({target_model})...", flush=True)
            try:
                agent_config = buat_agent_config(api_key, target_model)
                agent = AgentV(page=page, agent_config=agent_config)
                await agent.robotic_arm.click_checkbox()
                await agent.wait_for_challenge()
            except Exception as e:
                print(f"Error saat proses solver hCaptcha: {e}", flush=True)

            await page.wait_for_timeout(2000)
            await page.screenshot(path=f"vj_3_captcha_coba{percobaan}.png", full_page=True)

            if await cek_token_hcaptcha(page):
                print("hCaptcha TERPECAHKAN! Mengirim formulir...", flush=True)
                return await kirim_form_dan_cek(page)

            print(f"Token hCaptcha belum terisi pada percobaan ke-{percobaan}.", flush=True)
            return False

        elif jenis == "recaptcha":
            print("Terdeteksi Google reCAPTCHA, lanjut percobaan berikutnya...", flush=True)
            return False

        else:
            print("Tidak terdeteksi widget CAPTCHA di form, mencoba langsung klik tombol Create...", flush=True)
            return await kirim_form_dan_cek(page)

    except Exception as e:
        print(f"Error pada percobaan ke-{percobaan}: {e}", flush=True)
        try:
            if context and context.pages:
                await context.pages[0].screenshot(path=f"vj_error_coba{percobaan}.png", full_page=True)
        except Exception:
            pass
        return False
    finally:
        if context:
            await context.close()
        shutil.rmtree(user_data_dir, ignore_errors=True)


async def main():
    api_key = os.environ.get("GEMINI_API_KEY", "")

    async with async_playwright() as p:
        for percobaan in range(1, MAX_COBA_CAPTCHA + 1):
            sukses = await jalankan_satu_percobaan(p, percobaan, api_key)
            if sukses:
                print("\nSELESAI: Akun VPNJantit berhasil dibuat!", flush=True)
                return
        raise SystemExit("GAGAL: Akun belum berhasil dibuat setelah beberapa percobaan.")


if __name__ == "__main__":
    asyncio.run(main())
