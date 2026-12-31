package dev.droidworks.fixture

import app.morphe.patcher.patch.AppTarget
import app.morphe.patcher.patch.Compatibility
import app.morphe.patcher.patch.patch
import app.morphe.patcher.patch.resourceFile

@Suppress("unused")
val fixturePatch = patch(
    name = "Mark DroidWorks fixture",
    description = "Change the test APK's greeting.",
    default = false,
) {
    compatibleWith(
        Compatibility(
            packageName = "dev.droidworks.fixture",
            name = "DroidWorks Fixture",
            targets = listOf(AppTarget(version = "1.1"), AppTarget(version = "1.0")),
        ),
        Compatibility(
            packageName = "dev.droidworks.publicdemo",
            name = "DroidWorks Public Demo",
            targets = listOf(AppTarget(version = "1.1"), AppTarget(version = "1.0")),
        )
    )
    execute {
        val greeting = resourceFile("assets/greeting.txt")
        check(greeting.readText() == "Hello, Android!\n") { "Unexpected fixture greeting" }
        greeting.writeText("Hello, DroidWorks!\n")
    }
}
