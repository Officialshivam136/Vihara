package com.weddingbundle;

import java.net.URI;
import java.net.URISyntaxException;
import java.util.Locale;

/** Which server addresses the apps will talk to. Plain Java, so it can be tested on a computer. */
public final class ServerAddress {

    private ServerAddress() {
    }

    /**
     * Turn what was typed into "scheme://host[:port]", or null if it is not allowed.
     * HTTPS is required, except for the phone's own "localhost" (a USB cable to a computer).
     */
    public static String clean(String typed) {
        if (typed == null) {
            return null;
        }
        String text = typed.trim();
        if (text.isEmpty()) {
            return null;
        }
        if (!text.contains("://")) {
            String start = text.toLowerCase(Locale.ROOT).split("[:/]", 2)[0];
            boolean local = start.equals("localhost") || start.equals("127.0.0.1");
            text = (local ? "http://" : "https://") + text;
        }
        URI uri;
        try {
            uri = new URI(text);
        } catch (URISyntaxException e) {
            return null;
        }
        String scheme = uri.getScheme() == null ? "" : uri.getScheme().toLowerCase(Locale.ROOT);
        String host = uri.getHost() == null ? "" : uri.getHost().toLowerCase(Locale.ROOT);
        // a name before "@" is a classic way to disguise where a link really goes
        if (host.isEmpty() || uri.getUserInfo() != null || uri.getPort() > 65535) {
            return null;
        }
        boolean thisPhone = host.equals("localhost") || host.equals("127.0.0.1");
        if (!scheme.equals("https") && !(scheme.equals("http") && thisPhone)) {
            return null;
        }
        return scheme + "://" + host + (uri.getPort() == -1 ? "" : ":" + uri.getPort());
    }

    /** Is this link on the server itself? Anything else opens outside the app. */
    public static boolean sameServer(String server, String link) {
        if (server == null || link == null) {
            return false;
        }
        try {
            URI a = new URI(server);
            URI b = new URI(link);
            return a.getScheme().equalsIgnoreCase(b.getScheme())
                    && b.getHost() != null && a.getHost().equalsIgnoreCase(b.getHost())
                    && b.getUserInfo() == null
                    && port(a) == port(b);
        } catch (URISyntaxException | NullPointerException e) {
            return false;
        }
    }

    private static int port(URI uri) {
        if (uri.getPort() != -1) {
            return uri.getPort();
        }
        return "https".equalsIgnoreCase(uri.getScheme()) ? 443 : 80;
    }
}
