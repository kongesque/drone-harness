# A Natural Language UAV Control System Combining Large Language Models and Automatic Feedback

> Source: [Group 8 Project Proposal (Word document)](https://tku365-my.sharepoint.com/:w:/g/personal/411500324_o365_tku_edu_tw/IQCZT762tuofRoaQ4B3mikx2AThyHNa9d1NA2UGxdt7ymVY?e=033mDu)  
> Snapshot date: 2026-11-10

## A. Project Summary

Large language models (LLMs) allow users to control unmanned aerial vehicles (UAVs) through natural language. Recent systems can translate instructions such as "take off, rotate right 90 degrees, and land" into executable flight programs. However, basic control approaches often assume that the drone has completed the requested action once a command has been sent. In practice, commands may be lost or delayed, and the drone may only partially complete an action. If the system continues with the original plan without detecting a mismatch between the actual and expected states, the mission may fail or create a safety risk. Recent research has begun to incorporate feedback into the control process. This project focuses specifically on comparing each command's actual execution result with its requested target to verify that the drone has completed the task.

This project will develop a lightweight UAV control system built around an LLM agent. The system will first convert the user's natural language instructions into a sequence of structured flight tasks and check each task for safety before execution. After each task, an automatic feedback mechanism will read the drone's flight telemetry, compare the actual state with the requested target, identify execution deviations and their possible causes, and return structured feedback. The agent will then select a safe corrective action or report mission failure. The LLM will make decisions at the task level, while deterministic software will handle safety checks and execution verification.

The system will be tested in both simulation and physical drone experiments. Following evaluation approaches used in existing research, the simulation experiments will introduce repeatable failure scenarios and use the simulator's ground-truth state as the evaluation reference. A small set of missions will then be flown on a DJI RoboMaster TT to examine how the system operates with real telemetry, sensor noise, and Wi-Fi transmission delays.

## B. Project Objectives

The central question of this project is whether automatic feedback grounded in flight telemetry can improve the reliability of natural language UAV task execution compared with basic LLM control. The project therefore has four objectives:

1. Build an LLM agent that converts text instructions into structured flight tasks and executes them through a Python control interface shared by the simulator and the physical drone.

2. Design an automatic feedback mechanism that collects flight telemetry, verifies each task's execution result, and detects execution failures.

3. Implement a self-correction mechanism with a limit on corrective attempts, allowing the agent to retry or adjust its task plan after detecting a failure. Every command must pass safety validation. This mechanism will first be tested in simulation using deliberately introduced failure scenarios.

4. Evaluate reliability improvements over open-loop control through simulation and physical drone tests, and separately analyze the contributions of execution verification and LLM replanning.

To keep development and testing manageable, the initial action set will focus on a few basic operations: takeoff, landing, rotating left or right by a specified angle, ascending or descending by a specified distance, hovering and reporting status, and stopping or aborting the mission. Forward and backward movements may be included in demonstrations, but their actual travel distances cannot be reliably verified using basic Tello telemetry alone.

## C. Proposed Methodology (Implementation Methods and Details)

The proposed system will be developed through the following five stages:

### 1. System Architecture and Development Environment

The system will consist of four main components: an LLM-based agent, a Python-based drone control interface, a safety validation module, and a telemetry monitoring module. The DJI RoboMaster TT will be used as the physical drone platform. A simulation environment will also be established for testing and evaluating the system under controlled conditions.

A unified Python interface will be designed to support both simulated and physical drone operations, allowing the same high-level control logic to be used across different environments.

### 2. Natural Language Understanding and Task Planning

The LLM agent will interpret natural language instructions and convert them into structured drone actions. These actions will be organized into a sequence of executable tasks.

Before execution, the generated commands will be checked to ensure that they follow the required format and only contain supported actions. The LLM will handle high-level task planning, while deterministic Python functions will be responsible for low-level drone control.

### 3. Drone Control and Safety Validation

The system will initially support a limited set of basic drone actions, including takeoff, landing, rotating left or right, ascending, descending, hovering, and emergency stopping.

Before each command is executed, the safety validation module will check whether the requested action satisfies predefined safety constraints, such as altitude limits and battery requirements. Commands that violate these constraints will be rejected to prevent unsafe operations.

### 4. Automatic Feedback and Execution Verification

After each action is executed, the system will collect available telemetry data from the drone, such as altitude, yaw angle, and battery level.

The feedback module will compare the actual drone state with the expected state defined by the requested action. If the observed state does not meet the expected conditions, the system will identify the possible execution error and generate structured feedback for the LLM agent.

Based on this feedback, the agent may generate a corrective action, replan the remaining tasks, or stop the mission if the problem cannot be resolved. A limited number of retries and safety checks will be applied to prevent repeated or unsafe commands.

### 5. Simulation and Physical Drone Implementation

The system will first be tested in a simulation environment, where different execution failures can be introduced in a controlled manner. These scenarios may include command delays, command loss, and incomplete action execution.

After the simulation tests, the system will be deployed on the DJI RoboMaster TT to evaluate its performance under real-world conditions. The physical tests will focus on basic flight operations and the reliability of telemetry-based feedback, while considering practical factors such as sensor noise and wireless communication latency.

## D. Experimental Results or Analysis (A Feasible Approach Supported by Theory or Published Journal Research)

The experiments will evaluate the effectiveness of the proposed automatic feedback mechanism by comparing three control approaches:

- **Open-Loop LLM Control:** The LLM generates and executes drone commands without verifying whether each action has been successfully completed.

- **Rule-Based Verification:** The system checks the drone's actual state against the expected state after each action. However, it does not use the LLM to generate corrective plans.

- **Feedback-Driven LLM Replanning:** The system uses telemetry data to verify action execution. When an error is detected, structured feedback is provided to the LLM agent, which can generate corrective actions or replan the remaining tasks.

### 1. Simulation Experiments

The three control approaches will be evaluated under the same initial conditions and task scenarios. Different execution conditions will be introduced to examine system reliability, including:

- Normal command execution.

- Command delays.

- Command loss.

- Incomplete action execution.

- Telemetry delays or measurement noise.

Each approach will be tested across the selected scenarios to evaluate its ability to detect execution errors and maintain successful task completion.

### 2. Physical Drone Experiments

The proposed system will also be tested using the DJI RoboMaster TT. Physical experiments will focus on basic operations, such as takeoff, landing, rotation, and altitude adjustment.

These tests will evaluate whether the feedback mechanism can accurately monitor the drone's state and respond to differences between expected and observed execution results. Unlike simulation experiments, physical tests will focus on safe and controlled flight operations rather than intentionally introducing dangerous failures.

### 3. Evaluation Metrics

The system will be evaluated using the following metrics:

- **Task Success Rate:** The percentage of tasks successfully completed.

- **Execution Verification Accuracy:** The accuracy of identifying whether a drone action was successfully executed.

- **Failure Recovery Rate:** The percentage of execution failures that are successfully recovered through corrective actions or replanning.

- **Safety Violation Prevention:** The system's ability to identify and reject commands that violate predefined safety constraints.

- **Task Completion Time:** The total time required to complete a task, including feedback and replanning.

- **Replanning Attempts:** The number of corrective attempts required to recover from execution failures.

### 4. Experimental Analysis

The experimental results will be compared across the three control approaches to investigate the contribution of execution verification and LLM-based replanning.

The comparison between open-loop control and rule-based verification will demonstrate the benefits of checking actual drone execution results. The comparison between rule-based verification and feedback-driven LLM replanning will further evaluate whether LLM-based corrective planning improves the system's ability to recover from execution failures.

Finally, the simulation and physical drone results will be compared to examine the practical limitations of the proposed system under real-world conditions.

## E. Conclusion

This project proposes an LLM-based UAV control system that uses flight telemetry to establish an Observe, Verify, Diagnose, Correct loop. The same missions will be used to compare three approaches: open-loop control, rule-based verification, and feedback-driven replanning. These comparisons will separately examine how execution verification and LLM corrective planning contribute to reliability. The study will begin with repeatable failure scenarios in simulation, followed by a small set of RoboMaster TT flight tests to assess whether the approach can be applied to a physical drone.

## F. References

[1] D. Zhang, J. Ren, Y. Zhang et al., “SRDrone: LLM-driven self-refinement for embodied drone task planning.” [arXiv:2508.15501](https://arxiv.org/abs/2508.15501).

[2] W. Wang, Y. Li, L. Jiao, and J. Yuan, “Large Language Model-Driven Closed-Loop UAV Operation with Semantic Observations.” [arXiv:2507.01930](https://arxiv.org/abs/2507.01930).

[3] G. Chen, X. Yu, N. Ling, and L. Zhong, “TypeFly: Flying Drones with Large Language Model.” [arXiv:2312.14950](https://arxiv.org/abs/2312.14950).

[4] J. N. Ramos Silva and P. J. Burke, “An LLM-Agnostic, MAVLink-Based Drone Command and Control Interface and Agentic Harness Using the Model Context Protocol.” [arXiv:2601.15486](https://arxiv.org/abs/2601.15486).
