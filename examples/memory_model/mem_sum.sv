// This file is public domain, it can be freely copied without restrictions.
// SPDX-License-Identifier: CC0-1.0

`timescale 1ns/1ps

module mem_sum (
  input  logic        clk,
  input  logic        rst,
  input  logic        start,
  input  logic [7:0]  base,
  input  logic [7:0]  len,
  output logic        done,

  output logic        mem_en,
  output logic        mem_we,
  output logic [7:0]  mem_addr,
  output logic [31:0] mem_wdata,
  input  logic [31:0] mem_rdata
);

  typedef enum logic [2:0] {IDLE, READ, ADD, WRITE, FINISH} state_t;
  state_t state;

  logic [7:0]  count;
  logic [31:0] sum;

  assign mem_en    = (state == READ) || (state == WRITE);
  assign mem_we    = (state == WRITE);
  assign mem_addr  = base + count;
  assign mem_wdata = sum;
  assign done      = (state == FINISH);

  always_ff @(posedge clk) begin
    if (rst) begin
      state <= IDLE;
      count <= 0;
      sum   <= 0;
    end else begin
      case (state)
        IDLE: begin
          if (start) begin
            count <= 0;
            sum   <= 0;
            if (len == 0) state <= WRITE;
            else          state <= READ;
          end
        end
        READ: begin
          state <= ADD;
        end
        ADD: begin
          sum   <= sum + mem_rdata;
          count <= count + 1;
          if (count + 1 == len) state <= WRITE;
          else                  state <= READ;
        end
        WRITE:   state <= FINISH;
        FINISH:  state <= IDLE;
        default: state <= IDLE;
      endcase
    end
  end

endmodule
