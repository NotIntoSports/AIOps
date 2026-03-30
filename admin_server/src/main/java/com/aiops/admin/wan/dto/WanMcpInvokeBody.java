package com.aiops.admin.wan.dto;

import jakarta.validation.constraints.NotBlank;

import java.util.Map;

public record WanMcpInvokeBody(
        @NotBlank String tool,
        Map<String, Object> arguments
) {
}
