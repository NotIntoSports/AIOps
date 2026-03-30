package com.aiops.admin.wan;

import java.net.Inet4Address;
import java.net.Inet6Address;
import java.net.InetAddress;
import java.net.UnknownHostException;

/**
 * WAN (public-internet) targets only: rejects RFC1918, loopback, link-local, CGNAT-adjacent patterns.
 */
public final class PublicInetAddresses {

    private PublicInetAddresses() {
    }

    public static boolean isWanRoutable(InetAddress addr) {
        if (addr.isLoopbackAddress() || addr.isAnyLocalAddress() || addr.isMulticastAddress()) {
            return false;
        }
        if (addr.isLinkLocalAddress()) {
            return false;
        }
        if (addr instanceof Inet4Address v4) {
            byte[] b = v4.getAddress();
            int o1 = b[0] & 0xff;
            int o2 = b[1] & 0xff;
            if (o1 == 10) {
                return false;
            }
            if (o1 == 172 && o2 >= 16 && o2 <= 31) {
                return false;
            }
            if (o1 == 192 && o2 == 168) {
                return false;
            }
            if (o1 == 100 && o2 >= 64 && o2 <= 127) { // CGNAT 100.64.0.0/10
                return false;
            }
            if (o1 == 127) {
                return false;
            }
            if (o1 == 169 && o2 == 254) {
                return false;
            }
            return true;
        }
        if (addr instanceof Inet6Address v6) {
            if (v6.isIPv4CompatibleAddress()) {
                return false;
            }
            if (v6.isSiteLocalAddress()) {
                return false;
            }
            // ULA fc00::/7 (RFC 4193); Inet6Address#isUniqueLocalAddress() is Java 21+
            byte[] ib = v6.getAddress();
            if (ib.length >= 1 && (ib[0] & 0xfe) == 0xfc) {
                return false;
            }
            return true;
        }
        return true;
    }

    public static InetAddress resolveRequired(String hostOrIp) throws UnknownHostException {
        return InetAddress.getByName(hostOrIp.trim());
    }

    public static void requireWanHost(String hostOrIp) throws UnknownHostException {
        InetAddress a = resolveRequired(hostOrIp);
        if (!isWanRoutable(a)) {
            throw new IllegalArgumentException("host_not_public_routable:" + hostOrIp);
        }
    }
}
