package dev.droidworks.fixture

import app.morphe.patcher.extensions.InstructionExtensions.replaceInstruction
import app.morphe.patcher.patch.AppTarget
import app.morphe.patcher.patch.Compatibility
import app.morphe.patcher.patch.mutableClassDefBy
import app.morphe.patcher.patch.patch
import com.android.tools.smali.dexlib2.Opcode
import com.android.tools.smali.dexlib2.iface.instruction.formats.Instruction21c
import com.android.tools.smali.dexlib2.iface.reference.StringReference

@Suppress("unused")
val probePatch = patch(
    name = "Edit probe bytecode",
    description = "Exercise the Smali compiler and runtime on a synthetic instrumented app.",
    default = false,
) {
    compatibleWith(Compatibility(
        packageName = "dev.droidworks.probe",
        name = "DroidWorks probe",
        targets = listOf(AppTarget(version = "1.0", minSdk = 32), AppTarget(version = "1.1", minSdk = 32)),
    ))
    execute {
        val method = mutableClassDefBy("Ldev/droidworks/probe/Probe;").methods.single {
            it.name == "greeting" && it.parameterTypes.isEmpty() && it.returnType == "Ljava/lang/String;"
        }
        val instructions = method.implementation!!.instructions
        check(instructions.size == 2 && instructions[1].opcode == Opcode.RETURN_OBJECT)
        val original = instructions.first() as Instruction21c
        check(original.opcode == Opcode.CONST_STRING && (original.reference as StringReference).string == "before")
        method.replaceInstruction(0, """const-string v${original.registerA}, "after"""")
    }
}
