package com.aiops.admin.web;

import com.aiops.admin.entity.AuthCode;
import com.aiops.admin.repo.AuthCodeRepository;
import jakarta.servlet.http.HttpSession;
import lombok.RequiredArgsConstructor;
import org.springframework.stereotype.Controller;
import org.springframework.ui.Model;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;

import java.time.Duration;
import java.time.Instant;

@Controller
@RequiredArgsConstructor
public class OpsConsoleController {

    private static final long ONLINE_SECONDS = 90L;

    private final AuthCodeRepository authCodeRepository;

    @GetMapping("/ops/console/{licenseCode}")
    public String opsConsole(@PathVariable String licenseCode, HttpSession session, Model model) {
        if (!Boolean.TRUE.equals(session.getAttribute("MANAGE_AUTH"))) {
            return "redirect:/manage/login";
        }
        String code = licenseCode != null ? licenseCode.trim() : "";
        if (code.isEmpty()) {
            return "redirect:/manage";
        }
        var opt = authCodeRepository.findByCode(code);
        Instant now = Instant.now();
        if (opt.isEmpty() || !isOnline(opt.get(), now)) {
            return "redirect:/manage";
        }
        model.addAttribute("licenseCode", code);
        return "ops/console";
    }

    private static boolean isOnline(AuthCode code, Instant now) {
        Instant heartbeat = code.getLastHeartbeat();
        return heartbeat != null && Duration.between(heartbeat, now).getSeconds() <= ONLINE_SECONDS;
    }
}
