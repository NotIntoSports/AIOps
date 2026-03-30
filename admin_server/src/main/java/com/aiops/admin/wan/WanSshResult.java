package com.aiops.admin.wan;

public record WanSshResult(boolean ok, int exitStatus, String stdout, String stderr) {
}
