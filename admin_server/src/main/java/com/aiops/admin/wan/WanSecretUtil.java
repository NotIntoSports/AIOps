package com.aiops.admin.wan;

import java.util.Arrays;

public final class WanSecretUtil {

    private WanSecretUtil() {
    }

    public static char[] toChars(String s) {
        if (s == null || s.isEmpty()) {
            return new char[0];
        }
        return s.toCharArray();
    }

    public static void wipe(char[] arr) {
        if (arr != null) {
            Arrays.fill(arr, '\0');
        }
    }
}
