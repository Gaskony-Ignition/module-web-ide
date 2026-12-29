package com.gaskony.scriptide.gateway.routes;

import com.google.gson.JsonObject;
import com.google.gson.JsonParser;
import com.inductiveautomation.ignition.common.ImmutableBytes;
import com.inductiveautomation.ignition.common.db.namedquery.NamedQuery;
import com.inductiveautomation.ignition.common.resourcecollection.ChangeOperation;
import com.inductiveautomation.ignition.common.resourcecollection.PushException;
import com.inductiveautomation.ignition.common.resourcecollection.Resource;
import com.inductiveautomation.ignition.common.resourcecollection.ResourceBuilder;
import com.inductiveautomation.ignition.common.resourcecollection.ResourceId;
import com.inductiveautomation.ignition.common.resourcecollection.ResourcePath;
import com.inductiveautomation.ignition.common.resourcecollection.ResourceSignature;
import com.inductiveautomation.ignition.common.resourcecollection.RuntimeResourceCollection;
import com.inductiveautomation.ignition.gateway.dataroutes.RequestContext;
import com.inductiveautomation.ignition.gateway.project.ProjectManager;
import com.inductiveautomation.ignition.gateway.resourcecollection.PushOperation;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.mockito.Mockito;

import java.io.IOException;
import java.util.Optional;
import java.util.concurrent.CompletableFuture;
import java.util.function.Consumer;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.when;

/**
 * What a write answers when another user's write lands between its push and the read for the new signature.
 *
 * <p>Their signature handed back as ours passes the next save's {@code If-Match}, and that save overwrites
 * them with nobody told. So each write route is checked both ways: the signature of what it wrote, and none
 * once anything in the resource is somebody else's — also a part this route does not write itself, because
 * one signature covers the whole resource.</p>
 */
class WriteSignatureTest {

    private static final String PROJECT = "MyProject";
    private static final ResourcePath SCRIPT = HandlerSupport.decodePath("ignition/timer/Poll");
    private static final ResourcePath QUERY = new ResourcePath(NamedQuery.RESOURCE_TYPE, "Orders/Insert");
    private static final ResourcePath ENDPOINT =
        HandlerSupport.decodePath("com.inductiveautomation.webdev/resources/hook");

    private ProjectManager projectManager;
    private RequestContext req;
    private HttpServletResponse resp;

    @BeforeEach
    void setUp() {
        projectManager = Mockito.mock(ProjectManager.class);
        req = Mockito.mock(RequestContext.class, Mockito.RETURNS_DEEP_STUBS);
        resp = Mockito.mock(HttpServletResponse.class);
        when(projectManager.isMutable(PROJECT)).thenReturn(true);
    }

    private static ResourceSignature signature(ResourcePath path, String token) {
        return new ResourceSignature(new ResourceId(PROJECT, path), ImmutableBytes.ofString(token));
    }

    /** `resource` as the gateway holds it, under a stated signature: a real one takes a real push. */
    private Resource held(Resource resource, String token) {
        Resource now = Mockito.spy(resource);
        Mockito.doReturn(signature(resource.getResourcePath(), token)).when(now).getResourceSignature();
        when(projectManager.getResource(PROJECT, resource.getResourcePath())).thenReturn(Optional.of(now));
        RuntimeResourceCollection collection = Mockito.mock(RuntimeResourceCollection.class);
        when(collection.getResource(resource.getResourcePath())).thenReturn(Optional.of(now));
        when(projectManager.find(PROJECT)).thenReturn(Optional.of(collection));
        return now;
    }

    /** What the gateway does with the push: stamp the resource and, before it is read again, run `other`. */
    private void afterThePush(Consumer<ResourceBuilder> other) throws PushException {
        when(projectManager.push(any(PushOperation.class))).thenAnswer(call -> {
            PushOperation push = call.getArgument(0);
            Resource pushed = ChangeOperation.getResourceFromChange((ChangeOperation) push.getChanges().get(0));
            ResourceBuilder stored = pushed.toBuilder()
                .putAttribute("lastModification", "just now")
                .putAttribute("lastModificationSignature", "abc");
            other.accept(stored);
            held(stored.build(), "after");
            return CompletableFuture.completedFuture(null);
        });
    }

    private interface Write {
        Object call() throws IOException;
    }

    /** The signature the route answers with, or null, after `other` has landed behind its push. */
    private String answered(ResourcePath path, String body, Write write, Consumer<ResourceBuilder> other)
            throws IOException, PushException {
        when(req.getParameter("project")).thenReturn(PROJECT);
        when(req.getParameter("path")).thenReturn(path.getResourceType().equals(NamedQuery.RESOURCE_TYPE)
            ? path.getPath().toString() : HandlerSupport.encodePath(path));
        when(req.readBody()).thenReturn(body);
        HttpServletRequest raw = Mockito.mock(HttpServletRequest.class);
        when(raw.getHeader("If-Match")).thenReturn(signature(path, "read").toString());
        when(req.getRequest()).thenReturn(raw);
        afterThePush(other);

        JsonObject out = (JsonObject) write.call();

        assertThat(out.get("ok").getAsBoolean()).isTrue();
        return out.has("signature") ? out.get("signature").getAsString() : null;
    }

    private static final Consumer<ResourceBuilder> NOBODY = stored -> { };

    private static String after(ResourcePath path) {
        return signature(path, "after").toString();
    }

    // ==================== scripts ====================

    private String scriptWrite(Consumer<ResourceBuilder> other) throws IOException, PushException {
        givenScript();
        return answered(SCRIPT, "{\"source\":\"x = 1\\n\",\"key\":\"handleTimerEvent.py\"}",
            () -> new ScriptResourceRouteHandler(projectManager).write(req, resp), other);
    }

    private String attributesWrite(Consumer<ResourceBuilder> other) throws IOException, PushException {
        givenScript();
        return answered(SCRIPT, "{\"attributes\":{\"enabled\":false}}",
            () -> new ScriptAttributesRouteHandler(projectManager, new ScriptResourceRouteHandler(projectManager))
                .write(req, resp), other);
    }

    private void givenScript() {
        held(Resource.newBuilder().setResourceCollectionName(PROJECT).setResourcePath(SCRIPT)
            .putData("handleTimerEvent.py", "x = 0\n")
            .putAttribute("enabled", true).putAttribute("delay", 1000).build(), "read");
    }

    @Test
    @DisplayName("a script write answers with its own signature, and with none over somebody else's body or settings")
    void scriptContent() throws IOException, PushException {
        assertThat(scriptWrite(NOBODY)).isEqualTo(after(SCRIPT));
        assertThat(scriptWrite(theirs -> theirs.putData("handleTimerEvent.py", "x = 2\n"))).isNull();
        assertThat(scriptWrite(theirs -> theirs.putAttribute("delay", 5000))).isNull();
    }

    @Test
    @DisplayName("a script settings write answers with none over somebody else's body or other setting")
    void scriptAttributes() throws IOException, PushException {
        assertThat(attributesWrite(NOBODY)).isEqualTo(after(SCRIPT));
        assertThat(attributesWrite(theirs -> theirs.putData("handleTimerEvent.py", "x = 2\n"))).isNull();
        assertThat(attributesWrite(theirs -> theirs.putAttribute("delay", 5000))).isNull();
    }

    // ==================== named queries ====================

    private String queryWrite(boolean settings, Consumer<ResourceBuilder> other) throws IOException, PushException {
        NamedQuery query = NamedQueryRouteHandler.newQuery();
        query.setQuery("SELECT 1");
        held(Resource.newBuilder().copyFrom(NamedQueryCodecTest.build(query))
            .setResourceCollectionName(PROJECT).setResourcePath(QUERY).build(), "read");
        NamedQueryRouteHandler handler = new NamedQueryRouteHandler(projectManager, null);
        return settings
            ? answered(QUERY, "{\"settings\":{\"enabled\":false}}", () -> handler.writeSettings(req, resp), other)
            : answered(QUERY, "{\"sql\":\"SELECT 2\"}", () -> handler.writeContent(req, resp), other);
    }

    @Test
    @DisplayName("a query's SQL write answers with none over somebody else's SQL, setting or description")
    void queryContent() throws IOException, PushException {
        assertThat(queryWrite(false, NOBODY)).isEqualTo(after(QUERY));
        assertThat(queryWrite(false, theirs -> theirs.putData("query.sql", "SELECT 3"))).isNull();
        assertThat(queryWrite(false, theirs -> theirs.putAttribute("maxReturnSize", 7))).isNull();
        assertThat(queryWrite(false, theirs -> theirs.setDocumentation("theirs"))).isNull();
    }

    @Test
    @DisplayName("a query's settings write answers with none over somebody else's SQL, setting or description")
    void querySettings() throws IOException, PushException {
        assertThat(queryWrite(true, NOBODY)).isEqualTo(after(QUERY));
        assertThat(queryWrite(true, theirs -> theirs.putData("query.sql", "SELECT 3"))).isNull();
        assertThat(queryWrite(true, theirs -> theirs.putAttribute("maxReturnSize", 7))).isNull();
        assertThat(queryWrite(true, theirs -> theirs.setDocumentation("theirs"))).isNull();
    }

    @Test
    @DisplayName("a query's row limit is told from somebody else's by its last digit, which a double rounds away")
    void queryRowLimitBeyondADouble() throws IOException, PushException {
        assertThat(rowLimitWrite(NOBODY)).isEqualTo(after(QUERY));
        // As the gateway reads it from resource.json: a number whose digits Gson compares as doubles.
        assertThat(rowLimitWrite(theirs -> theirs.putAttribute("maxReturnSize",
            new com.inductiveautomation.ignition.common.gson.JsonParser().parse("9007199254740992")))).isNull();
    }

    private String rowLimitWrite(Consumer<ResourceBuilder> other) throws IOException, PushException {
        NamedQuery query = NamedQueryRouteHandler.newQuery();
        query.setQuery("SELECT 1");
        held(Resource.newBuilder().copyFrom(NamedQueryCodecTest.build(query))
            .setResourceCollectionName(PROJECT).setResourcePath(QUERY).build(), "read");
        return answered(QUERY, "{\"settings\":{\"maxReturnSize\":9007199254740993}}",
            () -> new NamedQueryRouteHandler(projectManager, null).writeSettings(req, resp), other);
    }

    @Test
    @DisplayName("JSON is the same whatever its key order and number form, and different in any digit or type")
    void sameJson() {
        for (String[] same : new String[][] {
            {"{\"a\":1,\"b\":[1,{\"c\":null}]}", "{\"b\":[1.0,{\"c\":null}],\"a\":1.0}"},
            {"1.0E16", "10000000000000000"}, {"9007199254740993", "9007199254740993.0"}, {"\"x\"", "\"x\""}}) {
            assertThat(HandlerSupport.sameJson(JsonParser.parseString(same[0]), JsonParser.parseString(same[1])))
                .as("%s and %s", same[0], same[1]).isTrue();
        }
        for (String[] other : new String[][] {
            {"9007199254740993", "9007199254740992"}, {"0.1", "0.10000000000000000001"}, {"1", "\"1\""},
            {"1", "true"}, {"[1,2]", "[2,1]"}, {"[1]", "[1,1]"}, {"{\"a\":1}", "{\"a\":1,\"b\":null}"},
            {"{\"a\":1}", "{\"b\":1}"}, {"{}", "[]"}, {"null", "0"}}) {
            assertThat(HandlerSupport.sameJson(JsonParser.parseString(other[0]), JsonParser.parseString(other[1])))
                .as("%s and %s", other[0], other[1]).isFalse();
        }
    }

    // ==================== Web Dev endpoint settings ====================

    private String endpointWrite(Consumer<ResourceBuilder> other) throws IOException, PushException {
        held(Resource.newBuilder().setResourceCollectionName(PROJECT).setResourcePath(ENDPOINT)
            .putData("config.json", "{\"resource-type\":\"python-resource\"}")
            .putData("doGet.py", "return None\n").build(), "read");
        return answered(ENDPOINT, "{\"method\":\"doGet\",\"settings\":{\"enabled\":true}}",
            () -> new WebDevConfigRouteHandler(projectManager).write(req, resp), other);
    }

    @Test
    @DisplayName("a Web Dev settings write answers with none over somebody else's settings or handler body")
    void webDevConfig() throws IOException, PushException {
        assertThat(endpointWrite(NOBODY)).isEqualTo(after(ENDPOINT));
        assertThat(endpointWrite(theirs -> theirs.putData("config.json", "{}"))).isNull();
        assertThat(endpointWrite(theirs -> theirs.putData("doGet.py", "return 1\n"))).isNull();
    }
}
