package com.aiops.admin.wan;

import com.microsoft.playwright.Browser;
import com.microsoft.playwright.BrowserType;
import com.microsoft.playwright.Page;
import com.microsoft.playwright.Playwright;
import com.microsoft.playwright.options.ScreenshotType;
import lombok.extern.slf4j.Slf4j;
import org.springframework.stereotype.Service;

import java.util.Base64;

@Slf4j
@Service
public class WanPlaywrightService {

    /** Returns PNG base64 or throws (caller maps to HTTP 502). */
    public String screenshotPngBase64(String url, int timeoutMs) {
        if (url == null || url.isBlank()) {
            throw new IllegalArgumentException("empty_url");
        }
        String u = url.trim();
        if (!u.startsWith("http://") && !u.startsWith("https://")) {
            throw new IllegalArgumentException("url_must_be_http");
        }
        int tout = Math.max(5000, timeoutMs);
        try (Playwright pw = Playwright.create()) {
            Browser browser = pw.chromium().launch(new BrowserType.LaunchOptions().setHeadless(true));
            try {
                Page page = browser.newPage();
                page.setDefaultTimeout(tout);
                page.navigate(u);
                byte[] png = page.screenshot(new Page.ScreenshotOptions().setType(ScreenshotType.PNG).setFullPage(false));
                return Base64.getEncoder().encodeToString(png);
            } finally {
                browser.close();
            }
        } catch (Exception e) {
            log.warn("wan playwright: {}", e.toString());
            throw new IllegalStateException("wan_web_verify_failed:" + e.getMessage(), e);
        }
    }
}
