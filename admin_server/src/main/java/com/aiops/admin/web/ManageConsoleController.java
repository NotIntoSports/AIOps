package com.aiops.admin.web;

import com.aiops.admin.config.AiOpsProperties;
import com.aiops.admin.config.PublicBaseUrlService;
import com.aiops.admin.entity.AiProvider;
import com.aiops.admin.entity.AuthCode;
import com.aiops.admin.repo.AiProviderRepository;
import com.aiops.admin.repo.AuthCodeRepository;
import com.aiops.admin.service.AuthCodeService;
import lombok.RequiredArgsConstructor;
import org.springframework.stereotype.Controller;
import org.springframework.ui.Model;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.servlet.mvc.support.RedirectAttributes;

import java.time.Duration;
import java.time.Instant;
import java.time.ZoneId;
import java.time.format.DateTimeFormatter;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

@Controller
@RequiredArgsConstructor
public class ManageConsoleController {

    private static final long ONLINE_SECONDS = 90L;
    private static final int AUTO_REFRESH_SECONDS = 5;
    private static final int AUTO_REFRESH_MS = AUTO_REFRESH_SECONDS * 1000;
    private static final DateTimeFormatter HEARTBEAT_FMT =
            DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm:ss").withZone(ZoneId.systemDefault());

    private final AuthCodeRepository authCodeRepository;
    private final AiProviderRepository aiProviderRepository;
    private final AuthCodeService authCodeService;
    private final AiOpsProperties aiOpsProperties;
    private final PublicBaseUrlService publicBaseUrlService;

    @GetMapping("/manage/login")
    public String loginPage() {
        return "manage/login";
    }

    @PostMapping("/manage/login")
    public String login(
            @RequestParam("username") String username,
            @RequestParam("password") String password,
            jakarta.servlet.http.HttpSession session
    ) {
        var m = aiOpsProperties.getManage();
        String cu = m.getUsername() != null ? m.getUsername().trim() : "";
        String cp = m.getPassword() != null ? m.getPassword() : "";
        if (!cp.isBlank() && cu.equals(username != null ? username.trim() : "") && cp.equals(password != null ? password : "")) {
            session.setAttribute("MANAGE_AUTH", Boolean.TRUE);
            session.setAttribute("MANAGE_USER", cu);
            return "redirect:/manage";
        }
        return "redirect:/manage/login?error=1";
    }

    @GetMapping("/manage")
    public String dashboard(Model model) {
        List<AuthCode> codes = authCodeRepository.findAllByOrderByIdDesc();
        Instant now = Instant.now();
        model.addAttribute("codes", codes);
        model.addAttribute("authPacks", buildAuthPackMap(codes));
        model.addAttribute("now", now);
        model.addAttribute("onlineSeconds", ONLINE_SECONDS);
        model.addAttribute("autoRefreshSeconds", AUTO_REFRESH_SECONDS);
        model.addAttribute("autoRefreshMs", AUTO_REFRESH_MS);
        model.addAttribute("publicBaseUrl", publicBaseUrlService.effectiveBaseUrl());
        model.addAttribute("defaultValidityHours", aiOpsProperties.getAuthCode().getDefaultValidityHours());
        model.addAttribute("maxValidityHours", aiOpsProperties.getAuthCode().getMaxValidityHours());
        return "manage/index";
    }

    @GetMapping("/manage/auth-codes/live")
    @ResponseBody
    public Map<String, Object> liveAuthCodes() {
        List<AuthCode> codes = authCodeRepository.findAllByOrderByIdDesc();
        Instant now = Instant.now();
        List<Map<String, Object>> rows = new ArrayList<>(codes.size());
        for (AuthCode code : codes) {
            rows.add(toLiveRow(code, now));
        }
        Map<String, Object> result = new LinkedHashMap<>();
        result.put("rows", rows);
        result.put("serverNow", now.toString());
        return result;
    }

    @PostMapping("/manage/auth-codes/generate")
    public String generateAuthCode(
            @RequestParam long totalQuota,
            @RequestParam(required = false) Integer validityHours,
            RedirectAttributes ra
    ) {
        int def = aiOpsProperties.getAuthCode().getDefaultValidityHours();
        int max = aiOpsProperties.getAuthCode().getMaxValidityHours();
        int hours = validityHours != null ? validityHours : def;
        hours = Math.min(Math.max(1, hours), Math.max(1, max));
        String pack = authCodeService.generateEncodedAuthPack(totalQuota, hours);
        ra.addFlashAttribute("generatedPack", pack);
        return "redirect:/manage";
    }

    @PostMapping("/manage/auth-codes/{id}/revoke")
    public String revoke(@PathVariable Long id) {
        authCodeRepository.findById(id).ifPresent(ac -> {
            ac.setStatus("REVOKED");
            authCodeRepository.save(ac);
        });
        return "redirect:/manage";
    }

    @PostMapping("/manage/auth-codes/{id}/reset-usage")
    public String resetUsage(@PathVariable Long id) {
        authCodeRepository.findById(id).ifPresent(ac -> {
            ac.setUsedTokens(0);
            authCodeRepository.save(ac);
        });
        return "redirect:/manage";
    }

    @GetMapping("/manage/providers")
    public String providers(Model model) {
        model.addAttribute("providers", aiProviderRepository.findAll());
        return "manage/providers";
    }

    @PostMapping("/manage/providers")
    public String createProvider(
            @RequestParam String name,
            @RequestParam String model,
            @RequestParam String apiKey,
            @RequestParam String baseUrl,
            @RequestParam(defaultValue = "0") int sortOrder,
            @RequestParam(required = false) String active
    ) {
        boolean on = "true".equalsIgnoreCase(active) || "on".equalsIgnoreCase(active);
        AiProvider p = AiProvider.builder()
                .name(name.trim())
                .model(model.trim())
                .apiKey(apiKey.trim())
                .baseUrl(baseUrl.trim().replaceAll("/+$", ""))
                .sortOrder(sortOrder)
                .active(on)
                .build();
        aiProviderRepository.save(p);
        return "redirect:/manage/providers";
    }

    @PostMapping("/manage/providers/{id}/toggle")
    public String toggleProvider(@PathVariable Long id) {
        aiProviderRepository.findById(id).ifPresent(p -> {
            p.setActive(!p.isActive());
            aiProviderRepository.save(p);
        });
        return "redirect:/manage/providers";
    }

    @PostMapping("/manage/providers/{id}/delete")
    public String deleteProvider(@PathVariable Long id) {
        aiProviderRepository.deleteById(id);
        return "redirect:/manage/providers";
    }

    private Map<Long, String> buildAuthPackMap(List<AuthCode> codes) {
        Map<Long, String> authPacks = new LinkedHashMap<>();
        for (AuthCode code : codes) {
            authPacks.put(code.getId(), authCodeService.encodeAuthPack(code.getCode()));
        }
        return authPacks;
    }

    private Map<String, Object> toLiveRow(AuthCode code, Instant now) {
        boolean online = isOnline(code, now);
        long used = code.getUsedTokens();
        long total = code.getTotalQuota();
        double pct = total > 0 ? (100.0 * used / total) : 0.0;
        double width = Math.max(0.0, Math.min(100.0, pct));

        Map<String, Object> row = new LinkedHashMap<>();
        row.put("id", code.getId());
        row.put("code", code.getCode());
        row.put("authPack", authCodeService.encodeAuthPack(code.getCode()));
        row.put("status", code.getStatus());
        row.put("online", online);
        row.put("lastComputerName", code.getLastComputerName());
        row.put("lastIp", code.getLastIp());
        row.put("bindMac", code.getBindMac());
        row.put("usedTokens", used);
        row.put("totalQuota", total);
        row.put("usageWidth", width);
        row.put("lastHeartbeatText", code.getLastHeartbeat() != null ? HEARTBEAT_FMT.format(code.getLastHeartbeat()) : null);
        row.put("lifetimeUsedTokens", code.getLifetimeUsedTokens());
        row.put("createdAtText", code.getCreatedAt() != null ? HEARTBEAT_FMT.format(code.getCreatedAt()) : null);
        return row;
    }

    private boolean isOnline(AuthCode code, Instant now) {
        Instant heartbeat = code.getLastHeartbeat();
        return heartbeat != null && Duration.between(heartbeat, now).getSeconds() <= ONLINE_SECONDS;
    }
}
