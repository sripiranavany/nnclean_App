# kotlinx.serialization and OkHttp ship their own consumer rules.
# Strip android.util.Log calls from release builds (defence in depth: the app never logs tokens).
-assumenosideeffects class android.util.Log {
    public static int v(...);
    public static int d(...);
    public static int i(...);
    public static int w(...);
    public static int e(...);
}
