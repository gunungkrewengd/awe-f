import asyncio
import os
from urllib.parse import urljoin
from patchright.async_api import async_playwright
from hcaptcha_challenger import AgentV, AgentConfig

URL_AWAL = "https://www.vpnjantit.com/"
TARGET_HOST = "indo9.vpnjantit.com"
USERNAME = "has7777"
PASSWORD = "has7777"
MAX_COBA_CAPTCHA = 3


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
    """Klik tombol/link; jika gagal pindah halaman atau kena iklan vignette, langsung buka URL href-nya."""
    await bersihkan_iklan(page)
    url_sebelum = page.url
    href = await locator.get_attribute("href")

    try:
        await locator.scroll_into_view_if_needed(timeout=5000)
        await locator.click(force=True, timeout=5000)
    except Exception as e:
        print(f"[{nama_langkah}] Klik gagal ({e}), coba lanjut via href...", flush=True)

    await page.wait_for_timeout(3000)

    if (
        href
        and not href.startswith("#")
        and not href.lower().startswith("javascript")
        and (page.url == url_sebelum or "#google_vignette" in page.url)
    ):
        tujuan = urljoin(url_sebelum, href)
        print(f"[{nama_langkah}] Belum berpindah ({page.url}), langsung buka: {tujuan}", flush=True)
        await page.goto(tujuan, wait_until="domcontentloaded", timeout=45000)
        await page.wait_for_timeout(3000)

    await bersihkan_iklan(page)
    print(f"[{nama_langkah}] URL sekarang: {page.url}", flush=True)


async def isi_input_aman(locator, teks):
    """Klik dan hapus atribut readonly sebelum mengisi kolom form."""
    await locator.scroll_into_view_if_needed()
    await locator.click(force=True)
    await locator.evaluate("el => el.removeAttribute('readonly')")
    await locator.fill(teks)


async def navigasi_ke_form(page):
    print("1. Membuka https://www.vpnjantit.com/ ...", flush=True)
    await page.goto(URL_AWAL, wait_until="domcontentloaded", timeout=45000)
    await page.wait_for_timeout(3000)
    await bersihkan_iklan(page)
    print(f"URL awal termuat: {page.url}", flush=True)

    menu_free_vpn = page.get_by_text("Free VPN", exact=True).first
    if not await menu_free_vpn.is_visible():
        tombol_menu = page.locator("header button, nav button").last
        if await tombol_menu.is_visible():
            await tombol_menu.click(force=True)
            await page.wait_for_timeout(1000)

    print("2. Klik menu Free VPN -> Free SSH Tunnel...", flush=True)
    try:
        await menu_free_vpn.hover(timeout=3000)
        await page.wait_for_timeout(500)
    except Exception:
        pass
    await menu_free_vpn.click(force=True)
    await page.wait_for_timeout(1000)

    link_ssh = page.locator('a:has-text("Free SSH Tunnel"):visible').first
    if await link_ssh.count() == 0:
        link_ssh = page.locator('a:has-text("Free SSH Tunnel"), a:has-text("SSH Tunnel")').first
    await klik_aman(page, link_ssh, "Free SSH Tunnel")

    print("3. Klik Select Indonesia...", flush=True)
    tombol_id = page.locator(
        'a:has-text("Select Indonesia"), button:has-text("Select Indonesia")'
    ).first
    await tombol_id.wait_for(state="visible", timeout=25000)
    await klik_aman(page, tombol_id, "Select Indonesia")
    await page.screenshot(path="vj_1_daftar_server.png", full_page=False)

    print(f"4. Mencari server {TARGET_HOST} (Indonesia 9)...", flush=True)
    tombol_langsung = page.locator(
        'a[href*="indo9" i]:has-text("Create"), a[href*="indonesia-9" i]:has-text("Create")'
    ).first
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

    print(f"URL halaman formulir: {page.url}", flush=True)
    return page.url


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


async def isi_dan_kirim(page, url_form, api_key):
    agent_config = AgentConfig(GEMINI_API_KEY=api_key)

    for percobaan in range(1, MAX_COBA_CAPTCHA + 1):
        print(f"\n=== PERCOBAAN FORM & HCAPTCHA KE-{percobaan} ===", flush=True)
        if percobaan > 1:
            await page.goto(url_form, wait_until="domcontentloaded", timeout=45000)
            await page.wait_for_timeout(3000)

        await bersihkan_iklan(page)

        input_user = page.locator('#cv-user, input[placeholder="myvpn123"], input[name*="user" i]').first
        await input_user.wait_for(state="visible", timeout=25000)
        input_pass = page.locator('#cv-pass, input[placeholder="Password"], input[name*="pass" i]').first

        await isi_input_aman(input_user, USERNAME)
        await page.wait_for_timeout(500)
        await isi_input_aman(input_pass, PASSWORD)
        await page.wait_for_timeout(800)
        await page.screenshot(path=f"vj_2_form_coba{percobaan}.png", full_page=True)

        print("Memecahkan hCaptcha dengan Gemini AI Solver...", flush=True)
        try:
            agent = AgentV(page=page, agent_config=agent_config)
            await agent.robotic_arm.click_checkbox()
            await agent.wait_for_challenge()
        except Exception as e:
            print(f"Error saat proses solver hCaptcha: {e}", flush=True)

        await page.wait_for_timeout(2000)
        await page.screenshot(path=f"vj_3_captcha_coba{percobaan}.png", full_page=True)

        if await cek_token_hcaptcha(page):
            print("hCaptcha TERPECAHKAN! Mengirim formulir...", flush=True)
            await bersihkan_iklan(page)
            tombol_submit = page.locator(
                'button:has-text("Create Username SSH Tunnel"), input[value*="Create Username" i]'
            ).first
            await tombol_submit.scroll_into_view_if_needed()
            await tombol_submit.click(force=True)

            await page.wait_for_timeout(8000)
            await bersihkan_iklan(page)
            await page.screenshot(path="vj_4_hasil.png", full_page=True)

            teks_hasil = await page.inner_text("body")
            print("\n=== CUPLIKAN HASIL HALAMAN ===", flush=True)
            print(teks_hasil[:1500], flush=True)
            return True

        print(f"Token hCaptcha belum terisi pada percobaan ke-{percobaan}.", flush=True)

    return False


async def main():
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise SystemExit("ERROR: Secret GEMINI_API_KEY belum ditambahkan di GitHub Secrets.")

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=False)
        context = await browser.new_context(
            viewport={"width": 1280, "height": 800},
            locale="en-US",
            timezone_id="Asia/Jakarta",
        )
        page = await context.new_page()

        try:
            url_form = await navigasi_ke_form(page)
            sukses = await isi_dan_kirim(page, url_form, api_key)
            if not sukses:
                raise SystemExit("GAGAL: hCaptcha belum berhasil dipecahkan setelah beberapa percobaan.")
        except Exception as e:
            print(f"TERJADI ERROR: {e}", flush=True)
            try:
                await page.screenshot(path="vj_error.png", full_page=True)
            except Exception:
                pass
            raise
        finally:
            await browser.close()


if __name__ == "__main__":
    asyncio.run(main())
