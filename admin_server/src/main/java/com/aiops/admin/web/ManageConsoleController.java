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

import java.time.Instant;
import java.util.List;

@Controller
@RequiredArgsConstructor
public class ManageConsoleController {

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
        model.addAttribute("now", now);
        model.addAttribute("onlineSeconds", 90L);
        model.addAttribute("publicBaseUrl", publicBaseUrlService.effectiveBaseUrl());
        model.addAttribute("defaultValidityHours", aiOpsProperties.getAuthCode().getDefaultValidityHours());
        model.addAttribute("maxValidityHours", aiOpsProperties.getAuthCode().getMaxValidityHours());
        return "manage/index";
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
}
