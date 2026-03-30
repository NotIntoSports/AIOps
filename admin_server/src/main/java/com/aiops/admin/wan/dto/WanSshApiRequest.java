package com.aiops.admin.wan.dto;

import jakarta.validation.constraints.NotBlank;

public record WanSshApiRequest(
        @NotBlank String host,
        int port,
        @NotBlank String username,
        @NotBlank String password,
        @NotBlank String command
) {
}
