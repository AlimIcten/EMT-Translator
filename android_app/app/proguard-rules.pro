# Keep Chaquopy Python runtime & Android bridge reflection entry points
-keep class com.chaquo.python.** { *; }
-dontwarn com.chaquo.python.**

# Keep Kotlin callback adapter invoked dynamically from Python (onEvent / invoke)
-keep class org.emt.emttranslator.bridge.EventCallbackAdapter { *; }

# Keep background services & providers invoked by Android framework / reflection
-keep class org.emt.background.** { *; }

# Keep Android Application & Activity
-keep class org.emt.emttranslator.EMTApplication { *; }
-keep class org.emt.emttranslator.MainActivity { *; }

# Preserve line numbers for readable crash reports if any occur
-keepattributes SourceFile,LineNumberTable
