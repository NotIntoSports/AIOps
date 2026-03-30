package com.aiops.admin.wan.dto;

import jakarta.validation.constraints.NotBlank;

public record WanWebVerifyApiRequest(
        @NotBlank String url,
        Integer timeoutMs
) {
}
