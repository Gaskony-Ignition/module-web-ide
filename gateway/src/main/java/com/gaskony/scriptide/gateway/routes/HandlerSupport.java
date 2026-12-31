package com.gaskony.scriptide.gateway.routes;

import com.gaskony.scriptide.common.ModuleConstants;
import com.google.gson.Gson;
import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;
import com.google.gson.JsonPrimitive;
import com.inductiveautomation.ignition.common.resourcecollection.Resource;
import com.inductiveautomation.ignition.common.resourcecollection.ResourcePath;
import com.inductiveautomation.ignition.common.resourcecollection.ResourceType;
import com.inductiveautomation.ignition.gateway.dataroutes.RequestContext;
import com.inductiveautomation.ignition.gateway.web.session.WebUiSession;
import jakarta.servlet.http.HttpServletResponse;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

import java.math.BigDecimal;
import java.util.Arrays;
import java.util.Collection;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.Optional;
import java.util.Set;
import java.util.stream.IntStream;

/**
 * Shared helpers for the JSON route handlers.
 *
 * <p>Everything here is shared rather than duplicated ON PURPOSE. CSRF and the
 * signature precedence are security primitives: two copies drift, and the copy
 * that does not get the fix is the one that silently keeps letting people
 * through.</p>
 */
final class HandlerSupport {

    private static final Logger logger = LoggerFactory.getLogger(HandlerSupport.class);

    /** Shared, thread-safe Gson instance. */
    static final Gson GSON = new Gson();

    /** For a document that goes on: without {@code serializeNulls} an explicit null is left out, and says nothing. */
    static final Gson WHOLE_GSON = new com.google.gson.GsonBuilder().serializeNulls().disableHtmlEscaping().create();

    /**
     * For writing a JSON DATA FILE back to a resource.
     *
     * Pretty-printed because the platform writes these files that way. A compact
     * rewrite of a Web Dev config.json is semantically identical and shows every
     * endpoint as fully rewritten in the next diff, which is exactly the
     * diff-noise the byte-fidelity rule exists to prevent for script bodies.
     */
    static final Gson PRETTY_GSON = new com.google.gson.GsonBuilder()
        .setPrettyPrinting()
        .disableHtmlEscaping()
        .create();

    /** HTTP 428 Precondition Required — not a constant in the servlet API. */
    static final int SC_PRECONDITION_REQUIRED = 428;

    /**
     * How long to wait for a resource push. The platform does the write; 30 s is
     * generous for a script body and still bounded, so a wedged push surfaces as a
     * 502 rather than hanging the request thread indefinitely.
     */
    static final long PUSH_TIMEOUT_SECONDS = 30;

    private HandlerSupport() { /* utility class */ }

    /** Set the status and return a uniform {@code {"error": "..."}} body. */
    static JsonObject error(HttpServletResponse response, int status, String message) {
        response.setStatus(status);
        JsonObject body = new JsonObject();
        body.addProperty("error", message);
        return body;
    }

    /**
     * Enforce CSRF for browser callers. Returns a non-null error body to reject,
     * or {@code null} to allow.
     *
     * <p>Only enforced when a {@link WebUiSession} is present: a caller without one
     * is not a browser and therefore not CSRF-exposed, and the route's
     * Administrator strategy has already vetted it. Within that branch it is
     * deny-by-default — a missing token rejects.</p>
     */
    static Object enforceCsrf(RequestContext req, HttpServletResponse resp) {
        Optional<? extends WebUiSession> sessionOpt;
        try {
            sessionOpt = WebUiSession.find(req);
        } catch (Exception e) {
            logger.debug("CSRF check: session lookup failed, treating as non-browser ({})",
                e.getMessage());
            return null;
        }
        if (sessionOpt.isEmpty()) {
            return null;
        }
        String expected = sessionOpt.get().getCsrfToken();
        String presented = req.getRequest().getHeader(WebUiSession.CSRF_TOKEN_HEADER);
        if (expected == null || presented == null || !expected.equals(presented)) {
            logger.debug("CSRF token missing or mismatched on a mutating request");
            return error(resp, HttpServletResponse.SC_FORBIDDEN, "CSRF token missing or invalid");
        }
        return null;
    }

    /**
     * The client's expected resource signature: the {@code If-Match} header wins,
     * else the request body's {@code baseSignature}.
     *
     * <p>The header is unquoted on the way in — see {@link #unquoteEtag}. The body
     * value is not: JSON has no entity-tag syntax, so a quote there is part of the
     * signature rather than framing around it.</p>
     */
    static String expectedSignature(RequestContext req, String bodySignature) {
        String ifMatch = req.getRequest().getHeader("If-Match");
        if (ifMatch != null && !ifMatch.isBlank()) {
            return unquoteEtag(ifMatch);
        }
        return bodySignature;
    }

    /**
     * Refuse a write to a resource this project does not hold, unless it is a
     * create or an override the caller asked for. Null to go on and create it.
     *
     * <p>Without this a page whose resource was renamed or deleted under it saves
     * to the old path and the old resource comes back. A create sends no
     * signature. The first save over an inherited resource sends the parent's, so
     * that one is compared with the {@code merged} copy: 404 when nothing is there
     * any more, 409 when what is there is not what the caller read.</p>
     *
     * @param taken the merged copy already holds what an unsigned write would create. The
     *     caller had not seen it, so that is a 409 and not an override nobody asked for.
     */
    static JsonObject refuseUnlessCreating(HttpServletResponse resp, String expected,
                                           Optional<Resource> merged, boolean taken, String noun,
                                           ResourcePath path, String project) {
        if (expected == null || expected.isBlank()) {
            if (taken) {
                return error(resp, HttpServletResponse.SC_CONFLICT, "'" + nameOf(path)
                    + "' already exists in " + project + ", inherited from a parent project, so "
                    + "nothing was written. Refresh the page to see it");
            }
        } else if (merged.isEmpty()) {
            return error(resp, HttpServletResponse.SC_NOT_FOUND, "No " + noun + " at "
                + path.getPath() + " in " + project
                + " any more. It was renamed or deleted on the gateway, so nothing was written");
        } else if (!expected.equals(merged.get().getResourceSignature().toString())) {
            return error(resp, HttpServletResponse.SC_CONFLICT, "This " + noun
                + " changed on the gateway since you opened it (concurrent edit)");
        }
        return null;
    }

    /**
     * Why this project cannot have its own copy of a resource, or empty when it can.
     *
     * <p>The platform takes the push of such a copy and then goes on using the parent's. It does so for a copy
     * the project already has, too, once the parent sets {@code overridable: false}: {@code merged} is then the
     * parent's. A project's own resource can carry the flag as well, for its children; that one it may write.</p>
     *
     * @param merged what the gateway uses in {@code project}
     */
    static Optional<String> notOverridable(Optional<Resource> merged, ResourcePath path, String project) {
        return merged.filter(resource -> isLocked(resource, project))
            .map(resource -> "The parent project does not allow '" + nameOf(path)
                + "' to be overridden, so nothing was written");
    }

    /** Whether what the gateway uses in {@code project} is a parent's copy that the project may not override. */
    static boolean isLocked(Resource merged, String project) {
        return !merged.isOverridable() && !project.equals(merged.getDefiningCollectionName());
    }

    /** The 409 for a signature that is not the own copy's: it can be that of the parent's, which the gateway uses instead. */
    static JsonObject changedOrLocked(HttpServletResponse resp, Optional<Resource> merged, ResourcePath path, String project,
                                      String changed) {
        JsonObject locked = refuseIfLocked(resp, merged, path, project, true);
        return locked != null ? locked : error(resp, HttpServletResponse.SC_CONFLICT, changed);
    }

    /**
     * A 409 when the parent does not let the resource be overridden, or null. For every write, and before the
     * signature is judged: the one a page read is the parent's, so a conflict would be the wrong reason.
     *
     * @param held the project has a copy of its own, which the gateway does not use
     */
    static JsonObject refuseIfLocked(HttpServletResponse resp, Optional<Resource> merged, ResourcePath path,
                                     String project, boolean held) {
        return notOverridable(merged, path, project).map(why -> {
            JsonObject body = error(resp, HttpServletResponse.SC_CONFLICT, held
                ? why + ". The gateway uses the parent's copy, not the one in " + project : why);
            body.addProperty("locked", true);
            return body;
        }).orElse(null);
    }

    /**
     * The inherited resource that a rename or an import to a name this project does not hold would override, if
     * nobody has confirmed it. One with no files is a folder: there is nothing in it to replace.
     *
     * @param confirmed the paths the caller has said may be overridden, as {@code wirePath} is written; may be null
     */
    static Optional<Resource> unconfirmedOverride(Optional<Resource> merged, String wirePath,
                                                  Collection<String> confirmed) {
        return merged.filter(resource -> !resource.getDataKeys().isEmpty()
            && (confirmed == null || !confirmed.contains(wirePath)));
    }

    /** Why such a rename or import is refused. */
    static String overrideQuestion(ResourcePath path, Resource inherited, String project) {
        return "'" + nameOf(path) + "' already exists in " + project + ", inherited from "
            + inherited.getDefiningCollectionName() + ", so nothing was written. Confirm the override to replace it "
            + "in " + project;
    }

    /**
     * The 409 for a rename nobody has confirmed: {@code overrides} lists each inherited resource it would override
     * and its project. The same request with those paths in {@code override} goes through.
     *
     * @param unconfirmed by wire path; not empty
     */
    static JsonObject askToOverride(HttpServletResponse resp, Map<String, Resource> unconfirmed, String project) {
        JsonArray overrides = new JsonArray();
        unconfirmed.forEach((path, inherited) -> {
            JsonObject row = new JsonObject();
            row.addProperty("path", path);
            row.addProperty("owner", inherited.getDefiningCollectionName());
            overrides.add(row);
        });
        Resource first = unconfirmed.values().iterator().next();
        JsonObject body = error(resp, HttpServletResponse.SC_CONFLICT,
            overrideQuestion(first.getResourcePath(), first, project)
                + (unconfirmed.size() > 1 ? " (" + (unconfirmed.size() - 1) + " more like it)" : ""));
        body.add("overrides", overrides);
        return body;
    }

    /** The path under the type, or the type itself for a Startup, Shutdown or Update script. */
    private static String nameOf(ResourcePath path) {
        return path.isResourceTypeFolder() ? path.getResourceType().typeId() : path.getPath().toString();
    }

    /**
     * An entity tag reduced to the signature inside it.
     *
     * <p>RFC 9110 §8.8.3 says an {@code ETag} is a quoted string, optionally with a
     * {@code W/} weak prefix, and this module emitted the bare signature until
     * 1.6.0. Both forms now reach the comparison as the same string, which is what
     * makes the change safe to deploy under a client that has not been reloaded: an
     * old page holds a bare signature and sends it bare, a new one holds a quoted
     * value its own reader has already stripped, and a proxy is free to add the
     * quoting to either. Comparing raw strings would turn any of those into a
     * permanent 409 that looks exactly like somebody else editing the file.</p>
     */
    static String unquoteEtag(String raw) {
        if (raw == null) {
            return null;
        }
        String value = raw.trim();
        if (value.startsWith("W/")) {
            value = value.substring(2).trim();
        }
        if (value.length() >= 2 && value.charAt(0) == '"' && value.charAt(value.length() - 1) == '"') {
            value = value.substring(1, value.length() - 1);
        }
        return value;
    }

    /**
     * Audit one successful change to a project resource. Never throws: the write
     * has already happened, and an audit gap is logged by {@link ExecAudit}.
     */
    static void auditChange(RequestContext req, String project, String target, String detail) {
        try {
            com.gaskony.scriptide.gateway.exec.ExecAudit audit =
                com.gaskony.scriptide.gateway.ws.ScriptIdeSocketRegistry.getExecAudit();
            if (audit == null) {
                return;
            }
            String actor = actorFor(req);
            String prefix = ModuleConstants.MOUNT_PATH_ALIAS + ":";
            String user = actor.startsWith(prefix) ? actor.substring(prefix.length()) : actor;
            audit.recordChange(user, req.getRequest().getRemoteAddr(), project, target, detail);
        } catch (RuntimeException e) {
            logger.debug("auditChange failed: {}", e.toString());
        }
    }

    /**
     * The signature to hand back after a write: that of the resource now on the gateway, but only while it
     * still holds what this request wrote — the same data files, byte for byte, the same attributes and the
     * same documentation, where a named query keeps its description. Empty otherwise.
     *
     * <p>A write is pushed, then the resource is read again for its signature, and another user's write can
     * land between the two. Their signature handed back as ours would let the next save pass {@code If-Match}
     * and overwrite them with no conflict. Without a signature the client keeps the one it sent, so that next
     * save is refused and the user sees the conflict. The platform's own modification attributes are not
     * compared: they change on every push.</p>
     */
    static Optional<String> signatureIfStillOurs(Optional<Resource> now, Resource pushed) {
        if (now.isEmpty()) {
            return Optional.empty();
        }
        Resource current = now.get();
        if (!current.getDataKeys().equals(pushed.getDataKeys())
                || !sameJson(ownAttributes(current), ownAttributes(pushed))
                || !Objects.requireNonNullElse(current.getDocumentation(), "")
                    .equals(Objects.requireNonNullElse(pushed.getDocumentation(), ""))) {
            return Optional.empty();
        }
        for (String key : pushed.getDataKeys()) {
            byte[] mine = pushed.getData(key).map(b -> b.getBytes()).orElse(null);
            byte[] theirs = current.getData(key).map(b -> b.getBytes()).orElse(null);
            if (!Arrays.equals(mine, theirs)) {
                return Optional.empty();
            }
        }
        return Optional.of(current.getResourceSignature().toString());
    }

    /** What the platform stamps on a resource at every push: who wrote it and when. */
    static final Set<String> MODIFICATION_ATTRIBUTES = Set.of("lastModification", "lastModificationSignature");

    private static JsonObject ownAttributes(Resource resource) {
        JsonObject out = new JsonObject();
        // Through text: the platform's JsonElement is its own shaded copy of Gson's.
        resource.getAttributes().forEach((name, value) -> out.add(name, JsonParser.parseString(String.valueOf(value))));
        MODIFICATION_ATTRIBUTES.forEach(out::remove);
        return out;
    }

    /**
     * Whether two JSON values are the same, whatever the order of their keys and however their numbers are
     * written. Not Gson's {@code equals}: that reads numbers as doubles, to which 9007199254740993 and
     * 9007199254740992 are one number.
     */
    static boolean sameJson(JsonElement a, JsonElement b) {
        if (a instanceof JsonObject mine && b instanceof JsonObject theirs) {
            return mine.keySet().equals(theirs.keySet())
                && mine.keySet().stream().allMatch(key -> sameJson(mine.get(key), theirs.get(key)));
        }
        if (a instanceof JsonArray mine && b instanceof JsonArray theirs) {
            return mine.size() == theirs.size()
                && IntStream.range(0, mine.size()).allMatch(i -> sameJson(mine.get(i), theirs.get(i)));
        }
        if (a instanceof JsonPrimitive mine && b instanceof JsonPrimitive theirs && mine.isNumber() && theirs.isNumber()) {
            if (mine.getAsString().equals(theirs.getAsString())) {
                return true;
            }
            try {
                return new BigDecimal(mine.getAsString()).compareTo(new BigDecimal(theirs.getAsString())) == 0;
            } catch (NumberFormatException e) {
                return false;
            }
        }
        return a.equals(b);
    }

    /** A resource signature as the {@code ETag} header value — quoted, per RFC 9110. */
    static String quoteEtag(String signature) {
        return "\"" + signature + "\"";
    }

    /**
     * The opaque actor for a {@code PushOperation} — used for audit and for
     * change-echo suppression. Prefers the authenticated username.
     */
    static String actorFor(RequestContext req) {
        String prefix = ModuleConstants.MOUNT_PATH_ALIAS + ":";
        try {
            Optional<? extends WebUiSession> sessionOpt = WebUiSession.find(req);
            if (sessionOpt.isPresent()) {
                String username = sessionOpt.get().getUserContext().getWebAuthUser()
                    .map(u -> u.getUserName()).orElse(null);
                if (username != null && !username.isBlank()) {
                    return prefix + username;
                }
            }
        } catch (Exception e) {
            logger.debug("actorFor: could not resolve session ({})", e.getMessage());
        }
        String actor = req.getActor();
        return (actor != null && !actor.isBlank())
            ? prefix + actor
            : ModuleConstants.MOUNT_PATH_ALIAS;
    }

    /** Encode a {@link ResourcePath} as {@code <moduleId>/<typeId>/<folder/name>}. */
    static String encodePath(ResourcePath rp) {
        ResourceType rt = rp.getResourceType();
        String tail = rp.getPath().toString();
        return rt.moduleId() + "/" + rt.typeId() + (tail.isEmpty() ? "" : "/" + tail);
    }

    /**
     * Decode {@code <moduleId>/<typeId>[/<name>]} into a {@link ResourcePath}.
     *
     * <p>A two-segment value addresses the type's SINGLETON resource (empty name)
     * — which is exactly how startup, shutdown and update are stored on disk, so
     * this branch is load-bearing rather than defensive.</p>
     *
     * @throws IllegalArgumentException when blank, malformed, or containing a
     *         path-traversal segment.
     */
    static ResourcePath decodePath(String raw) {
        if (raw == null || raw.isBlank()) {
            throw new IllegalArgumentException("Missing resource path");
        }
        List<String> parts = List.of(raw.split("/", 3));
        if (parts.size() < 2 || parts.get(0).isBlank() || parts.get(1).isBlank()) {
            throw new IllegalArgumentException(
                "Malformed resource path (expected <moduleId>/<typeId>[/<name>]): " + raw);
        }
        if (parts.size() == 2 || parts.get(2).isBlank()) {
            return new ResourcePath(new ResourceType(parts.get(0), parts.get(1)), "");
        }
        String name = parts.get(2);
        for (String segment : name.split("/", -1)) {
            if (segment.equals(".") || segment.equals("..")) {
                throw new IllegalArgumentException(
                    "Illegal path-traversal segment in resource path: " + raw);
            }
        }
        return new ResourcePath(new ResourceType(parts.get(0), parts.get(1)), name);
    }
}
