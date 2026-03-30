package com.aiops.admin.wan.dto;

import jakarta.validation.constraints.NotBlank;

public record WanPipelineApiRequest(
        @NotBlank String host,
        int port,
        @NotBlank String username,
        @NotBlank String password,
        @NotBlank String sshCommand,
        String verifyUrl,
        Integer verifyTimeoutMs
) {
}
